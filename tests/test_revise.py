"""Tests for the annotation-driven revise path (no gapseq required)."""
from pathlib import Path

from gemflow.core import workflow as w
from gemflow.commands import revise as gemflow_revise
from gemflow.commands.pre_draft import run as pre_draft_run

TABLE_HEADER = "pathway\trxn\tname\tec\tqseqid\tstitle\tstatus\tbitscore"
ANN_HEADER = "gene\tko\tec\tfunction\tsource"


def _make_run(tmp_path: Path, monkeypatch, with_second: bool = True) -> Path:
    monkeypatch.setattr(w, "RUNS", tmp_path)
    d = tmp_path / "rev1"
    d.mkdir()
    rows = [
        TABLE_HEADER,
        "P1\trxn00001_c0\tFake dehydrogenase\t1.1.1.1\tsubj1\tgene1\tbad_blast\t50",
    ]
    if with_second:
        rows.append(
            "P2\trxn00002_c0\tFake kinase\t2.7.1.1\tsubj2\tgene2\tno_blast\t10")
    (d / "fake-all-Reactions.tbl").write_text("\n".join(rows) + "\n",
                                              encoding="utf-8")
    anns = [ANN_HEADER,
            "gene1\t\t1.1.1.1\tdehydrogenase\tliterature"]
    if with_second:
        anns.append("gene2\t\t2.7.1.1\tkinase\tliterature")
    (d / "annotations.tsv").write_text("\n".join(anns) + "\n", encoding="utf-8")
    return d


def test_revise_report_only(tmp_path, monkeypatch):
    d = _make_run(tmp_path, monkeypatch)
    res = gemflow_revise.revise("rev1", apply_level=0)
    assert res["status"] == "report_only"
    assert res["pre_draft"]["candidates"] == 2
    assert res["pre_draft"]["promoted"] == 0
    text = (d / "fake-all-Reactions.tbl").read_text(encoding="utf-8")
    assert "bad_blast" in text and "good_blast" not in text


def test_revise_rxn_file_scope_and_bom(tmp_path, monkeypatch):
    _make_run(tmp_path, monkeypatch)
    fix = tmp_path / "fixes.txt"
    fix.write_text("\ufeff# my list\nrxn00002_c0\n", encoding="utf-8")
    res = gemflow_revise.revise("rev1", rxn_file=str(fix), apply_level=0)
    assert res["scope"] == ["rxn00002_c0"]
    assert res["pre_draft"]["selected"] == 1


def test_pre_draft_promotion_writes_backup(tmp_path, monkeypatch):
    d = _make_run(tmp_path, monkeypatch)
    res = pre_draft_run(d, auto_promote=1, threshold=200)
    assert res["promoted"] == 2
    text = (d / "fake-all-Reactions.tbl").read_text(encoding="utf-8")
    assert text.count("good_blast") == 2
    assert list(d.glob("*.bak_predraft_*"))


def test_apply_without_annotations_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "RUNS", tmp_path)
    d = tmp_path / "rev2"
    d.mkdir()
    (d / "fake-all-Reactions.tbl").write_text(TABLE_HEADER + "\n",
                                              encoding="utf-8")
    try:
        gemflow_revise.revise("rev2", apply_level=0)
    except ValueError as exc:
        assert "annotations.tsv" in str(exc)
    else:
        raise AssertionError("expected ValueError")
