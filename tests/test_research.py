"""Tests for the evidence-gated LLM literature layer (APIs mocked)."""
import json

import gemflow_research as gr
import gemflow_workflow as w

FAKE_PAPERS = [{
    "pmid": "123", "pmcid": "", "year": "2020", "authors": "A B",
    "title": "Auxotrophy of X",
    "abstract": "Strain X is auxotrophic for leucine on minimal medium.",
}]

FAKE_FACTS = {"facts": [{
    "phenotype": "auxotrophy", "target": "leucine",
    "statement": "auxotroph", "pmid": "123",
    "quote": "auxotrophic for leucine", "confidence": "high",
}]}


def test_research_verify_apply_chain(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "RUNS", tmp_path)
    monkeypatch.setattr(gr, "eupmc_search",
                        lambda q, page_size=10: FAKE_PAPERS)
    monkeypatch.setattr(gr, "_llm_json", lambda messages: FAKE_FACTS)

    r = gr.research("r1", "X strain")
    assert r["n_papers"] == 1
    assert r["n_facts"] == 1

    monkeypatch.setattr(gr, "eupmc_fetch", lambda pmid: {
        "pmid": "123", "title": "Auxotrophy of X", "year": "2020",
        "abstract": "Strain X is auxotrophic for leucine on minimal medium."})
    v = gr.verify_citations("r1")
    assert v["n_verified"] == 1
    assert v["n_quote_mismatch"] == 0

    a = gr.apply_facts("r1")
    assert a["n_applied"] == 1
    text = (tmp_path / "r1" / "expected_auxotrophy.tsv").read_text(
        encoding="utf-8")
    assert "condition\texpected" in text
    assert "cpd00107\t1" in text


def test_verify_flags_not_found_and_mismatch(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "RUNS", tmp_path)
    d = tmp_path / "r2"
    d.mkdir()
    (d / "literature_facts.json").write_text(json.dumps({
        "facts": [
            {"phenotype": "auxotrophy", "target": "leucine",
             "statement": "auxotroph", "pmid": "404",
             "quote": "auxotrophic for leucine"},
            {"phenotype": "auxotrophy", "target": "valine",
             "statement": "prototroph", "pmid": "500",
             "quote": "totally unrelated sentence"},
        ]}), encoding="utf-8")

    def fake_fetch(pmid):
        if pmid == "404":
            return None
        return {"pmid": pmid, "title": "T", "year": "2021",
                "abstract": "something else entirely"}

    monkeypatch.setattr(gr, "eupmc_fetch", fake_fetch)
    v = gr.verify_citations("r2")
    assert v["n_not_found"] == 1
    assert v["n_quote_mismatch"] == 1
    assert v["n_verified"] == 0

    a = gr.apply_facts("r2")
    assert a["n_applied"] == 0
    assert "condition\texpected" in (tmp_path / "r2" /
                                     "expected_auxotrophy.tsv").read_text(
        encoding="utf-8")


def test_research_without_key_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "RUNS", tmp_path)
    monkeypatch.setattr(gr, "eupmc_search",
                        lambda q, page_size=10: FAKE_PAPERS)
    monkeypatch.setattr(gr, "_load_key", lambda: "")
    try:
        gr.research("r3", "X strain")
    except RuntimeError as exc:
        assert "DEEPSEEK_API_KEY" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")
