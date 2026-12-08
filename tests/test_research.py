"""Tests for the evidence-gated LLM literature layer (APIs mocked)."""
import json

from gemflow.commands import research as gr
from gemflow.core import workflow as w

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
    monkeypatch.setattr(gr, "_llm_json", lambda messages, **kw: FAKE_FACTS)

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


def test_research_without_key_reports_error(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "RUNS", tmp_path)
    monkeypatch.setattr(gr, "eupmc_search",
                        lambda q, page_size=10: FAKE_PAPERS)
    monkeypatch.setattr(gr, "_load_key", lambda: "")
    r = gr.research("r3", "X strain")
    assert r["n_facts"] == 0
    assert any("DEEPSEEK_API_KEY" in e for e in r["errors"])


def test_hypothesis_verified_via_search(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "RUNS", tmp_path)
    d = tmp_path / "r4"
    d.mkdir()
    (d / "literature_facts.json").write_text(json.dumps({
        "species": "X strain",
        "facts": [{"phenotype": "auxotrophy", "target": "leucine",
                   "statement": "auxotroph", "pmid": "", "quote": "",
                   "source": "hypothesis"}]}), encoding="utf-8")
    monkeypatch.setattr(gr, "eupmc_search", lambda q, page_size=3: [{
        "pmid": "999", "title": "X strain leucine requirement", "year": "2021",
        "abstract": "X strain is auxotrophic for leucine on minimal medium."}])
    v = gr.verify_citations("r4")
    assert v["n_verified"] == 1
    assert v["facts"][0]["derived"] == "hypothesis_verified"
    assert v["facts"][0]["pmid"] == "999"


def test_apply_filters_mutant_and_expands_amino_acids(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "RUNS", tmp_path)
    d = tmp_path / "r5"
    d.mkdir()
    (d / "facts_verified.json").write_text(json.dumps({"facts": [
        {"phenotype": "auxotrophy", "target": "amino acids",
         "statement": "prototroph", "condition": "minimal medium",
         "condition_class": "wild_type", "citation_status": "ok",
         "pmid": "1", "source": "paper"},
        {"phenotype": "auxotrophy", "target": "riboflavin",
         "statement": "auxotroph", "condition": "ΔribA strain",
         "condition_class": "mutant", "citation_status": "ok",
         "pmid": "2", "source": "paper"},
        {"phenotype": "auxotrophy", "target": "leucine",
         "statement": "auxotroph", "condition": "minimal medium",
         "condition_class": "wild_type", "citation_status": "ok",
         "pmid": "3", "source": "hypothesis",
         "derived": "hypothesis_verified"},
    ]}), encoding="utf-8")
    monkeypatch.setattr(gr, "_nutrient_map", lambda run_id: {})
    res = gr.apply_facts("r5")
    assert res["n_applied"] == 20           # plural -> all 20 amino acids
    assert res["skipped_by_reason"].get("condition_class=mutant") == 1
    assert res["skipped_by_reason"].get("hypothesis_only") == 1
    text = (d / "expected_auxotrophy.tsv").read_text(encoding="utf-8")
    assert text.count("\t0") == 20
    assert "cpd00107\t0" in text


def test_apply_substrate_and_essential(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "RUNS", tmp_path)
    d = tmp_path / "r6"
    d.mkdir()
    (d / "facts_verified.json").write_text(json.dumps({"facts": [
        {"phenotype": "substrate", "target": "glucose",
         "statement": "grows", "condition": "minimal medium",
         "condition_class": "wild_type", "citation_status": "ok",
         "pmid": "1", "source": "paper"},
        {"phenotype": "substrate", "target": "acetate",
         "statement": "no_growth", "condition": "minimal medium",
         "condition_class": "wild_type", "citation_status": "ok",
         "pmid": "2", "source": "paper"},
        {"phenotype": "essential", "target": "ribA",
         "statement": "essential", "condition": "minimal medium",
         "condition_class": "wild_type", "citation_status": "ok",
         "pmid": "3", "source": "paper"},
    ]}), encoding="utf-8")
    (d / "gene_map.tsv").write_text("b0001\tribA\n", encoding="utf-8")
    monkeypatch.setattr(gr, "_nutrient_map", lambda run_id: {})
    res = gr.apply_facts("r6")
    assert res["applied_by_kind"]["substrate"] == 2
    assert res["applied_by_kind"]["essential"] == 1
    sub = (d / "expected_substrate.tsv").read_text(encoding="utf-8")
    assert "cpd00027\t1" in sub and "cpd00029\t0" in sub
    ess = (d / "expected_essential.tsv").read_text(encoding="utf-8")
    assert "b0001\t1" in ess


def test_hypothesis_direction_gate(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "RUNS", tmp_path)
    d = tmp_path / "r7"
    d.mkdir()
    (d / "literature_facts.json").write_text(json.dumps({
        "species": "X strain",
        "facts": [{"phenotype": "auxotrophy", "target": "riboflavin",
                   "statement": "auxotroph", "pmid": "", "quote": "",
                   "source": "hypothesis"}]}), encoding="utf-8")
    monkeypatch.setattr(gr, "eupmc_search", lambda q, page_size=3: [{
        "pmid": "999", "title": "Riboflavin metabolism in X strain",
        "year": "2021",
        "abstract": "We studied riboflavin metabolism in X strain."}])
    v = gr.verify_citations("r7")
    assert v["n_verified"] == 0
    assert v["n_direction_unverified"] == 1


def test_repeats_auto_temperature(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "RUNS", tmp_path)
    monkeypatch.setattr(gr, "eupmc_search",
                        lambda q, page_size=10: FAKE_PAPERS)
    seen = {}

    def fake_llm(messages, **kw):
        seen.update(kw)
        return FAKE_FACTS

    monkeypatch.setattr(gr, "_llm_json", fake_llm)
    r = gr.research("r8", "X strain", repeats=2, temperature=0.0)
    assert seen.get("temperature") == 0.3
    assert r["temperature"] == 0.3


def test_research_merges_previous_facts(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "RUNS", tmp_path)
    monkeypatch.setattr(gr, "eupmc_search",
                        lambda q, page_size=10: FAKE_PAPERS)
    state = {"facts": FAKE_FACTS["facts"]}
    monkeypatch.setattr(gr, "_llm_json", lambda m, **kw: state)
    gr.research("r9", "X strain", phenotypes="auxotrophy")
    state["facts"] = [{"phenotype": "substrate", "target": "glucose",
                       "statement": "grows", "pmid": "123",
                       "quote": "grows on glucose", "source": "paper"}]
    gr.research("r9", "X strain", phenotypes="substrate")
    rec = json.loads((tmp_path / "r9" / "literature_facts.json").read_text(
        encoding="utf-8"))
    assert len(rec["facts"]) == 2
    assert set(rec["phenotypes"]) == {"auxotrophy", "substrate"}


def test_substrate_name_normalization():
    assert gr._norm_name("beta-Lactose-e0") == "lactose"
    assert gr._norm_name("(R)-1,2-Propanediol-e0") == "1,2 propanediol"
    assert gr._norm_name("L-1,2-propanediol") == "1,2 propanediol"
    assert gr._norm_name("sulfoquinovose-e0") == "sulfoquinovose"
    assert gr._norm_name("D-Glucose") == "glucose"


def test_ablation_layers(tmp_path, monkeypatch):
    from gemflow.commands.ablation import ablation
    monkeypatch.setattr(w, "RUNS", tmp_path)
    d = tmp_path / "ab1"
    d.mkdir()
    (d / "model.xml").write_text("<xml/>", encoding="utf-8")
    (d / "model_curated_1.xml").write_text("<xml/>", encoding="utf-8")
    (d / "gold.tsv").write_text(
        "condition\texpected\ncpd00107\t1\ncpd00084\t0\n", encoding="utf-8")
    (d / "facts_applied.json").write_text(json.dumps({
        "applied": [{"cpd": "cpd00107", "expected": 1}]}), encoding="utf-8")

    seen_models = []

    def fake_validate(run_id, dataset, kind, model_path=""):
        seen_models.append(model_path)
        return {
            "accuracy": 0.75, "f1": 0.8, "mcc": 0.5,
            "TP": 2, "FP": 1, "TN": 1, "FN": 0,
            "details": [
                {"condition": "cpd00107", "expected": 1, "predicted": False},
                {"condition": "cpd00084", "expected": 0, "predicted": True},
            ],
        }

    monkeypatch.setattr("gemflow_validate.validate", fake_validate)
    res = ablation("ab1", "auxotrophy", str(d / "gold.tsv"))
    layers = res["layers"]
    assert [x["layer"] for x in layers] == \
        ["A_gapseq", "B_deterministic", "C_LLM_facts"]
    assert len(seen_models) == 2  # A on model.xml, B on curated
    c = layers[2]
    assert c["facts_applied"] == 1
    assert c["gold_conditions_covered_by_facts"] == 1
    assert c["fix_targets_for_curate"] == 1
    assert c["fix_targets"][0]["suggested_rule"].startswith("R2")
    assert (d / "ablation.tsv").exists()
