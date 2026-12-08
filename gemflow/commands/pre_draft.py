#!/usr/bin/env python3
"""Pre-draft audit: gapseq table rows vs annotation evidence.

Runs between find-transport and draft (stdlib only, so it works in the gapseq
env). It never invents a reaction: it promotes existing table rows whose
status is bad_blast/no_blast when eggNOG/InterPro evidence matches their EC or
gene id, and reports annotation hits that have no table row (those need R7 with
an explicit reaction template).
"""
from __future__ import annotations

import argparse
import csv
import shutil
import time
from pathlib import Path


def read_tsv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", errors="replace", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def read_table(path: Path):
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    comments = [ln for ln in lines if ln.startswith("#")]
    body = [ln for ln in lines if ln.strip() and not ln.startswith("#")]
    if not body:
        return comments, [], []
    header = body[0].split("\t")
    rows = [dict(zip(header, ln.split("\t"))) for ln in body[1:]]
    return comments, header, rows


def _ec_values(value: str) -> list[str]:
    return [x.strip() for x in str(value or "").replace(";", ",").split(",")
            if x.strip() and x.strip() != "-"]


def _match_ec(table_ec: str, ann_ec: str) -> bool:
    """Exact EC match (any of comma-separated values on either side)."""
    return any(t == a for t in _ec_values(table_ec) for a in _ec_values(ann_ec))


def _number(value, default=None):
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return default


def _quality(hit: dict, max_evalue: float, min_pident: float,
             min_qcov: float, min_scov: float) -> tuple[bool, str]:
    """Return (passes, reason). Manual/non-eggnog evidence has no alignment."""
    source = (hit.get("source") or "").strip().lower()
    if source != "eggnog":
        return True, "manual"
    ev = _number(hit.get("confidence"))
    pident = _number(hit.get("pident"))
    qcov = _number(hit.get("qcov"))
    scov = _number(hit.get("scov"))
    if ev is None or pident is None or qcov is None or scov is None:
        return False, "missing_quality"
    if ev > max_evalue:
        return False, "evalue"
    if pident < min_pident:
        return False, "pident"
    if qcov < min_qcov:
        return False, "qcov"
    if scov < min_scov:
        return False, "scov"
    lvl = (hit.get("max_annot_lvl") or "").strip()
    if lvl.startswith("1|") or "|root" in lvl:
        return False, "annotation_level"
    return True, "ok"


def _query_id(row: dict) -> str:
    """gapseq's qseqid is the BLAST subject; the genome protein is stitle[0]."""
    stitle = (row.get("stitle") or "").strip()
    return stitle.split(maxsplit=1)[0] if stitle else ""


def run(run_dir: str | Path, auto_promote: int = 0, threshold: float = 200.0,
        only_rxns: set[str] | None = None, max_evalue: float = 1e-10,
        min_pident: float = 30.0, min_qcov: float = 75.0,
        min_scov: float = 70.0) -> dict:
    d = Path(run_dir)
    tables = sorted(d.glob("*-all-Reactions.tbl"))
    if not tables:
        return {"table": None, "annotations": 0, "candidates": 0,
                "no_annotation_hit": 0, "annotations_without_row": 0,
                "promoted": 0, "error": "no all-Reactions.tbl"}
    table = tables[0]
    anns = read_tsv(d / "annotations.tsv")
    comments, fields, rows = read_table(table)
    if not rows:
        return {"table": str(table), "annotations": len(anns), "candidates": 0,
                "no_annotation_hit": 0, "annotations_without_row": 0,
                "promoted": 0, "error": "empty table"}

    header = ["pathway", "rxn", "name", "ec", "qseqid", "query_id", "status",
              "bitscore", "annotation_source", "annotation_hit", "match_type",
              "quality", "action", "row_index"]
    candidates, audit = [], []
    for row_index, r in enumerate(rows):
        status = (r.get("status") or "").strip()
        if status not in ("bad_blast", "no_blast"):
            continue
        try:
            bits = float(r.get("bitscore") or 0)
        except ValueError:
            bits = 0.0
        if bits >= threshold:
            continue
        query_id = _query_id(r)
        row_ec = r.get("ec", "")
        base = {
            "pathway": r.get("pathway", ""), "rxn": r.get("rxn", ""),
            "name": r.get("name", ""), "ec": row_ec,
            "qseqid": r.get("qseqid", ""), "query_id": query_id,
            "status": status, "bitscore": r.get("bitscore", ""),
            "row_index": row_index,
        }

        def pick(annotations, match_type):
            """First annotation passing EC and alignment-quality thresholds."""
            ec_hits = [x for x in annotations if _match_ec(row_ec, x.get("ec", ""))]
            reasons = []
            for x in ec_hits:
                ok, reason = _quality(x, max_evalue, min_pident, min_qcov, min_scov)
                if ok:
                    matched_ec = next((a for a in _ec_values(x.get("ec", ""))
                                       if a in _ec_values(row_ec)), "")
                    return x, match_type, matched_ec, "ok"
                reasons.append(reason)
            if ec_hits:
                return None, match_type, "", reasons[0] if reasons else "low_quality"
            return None, "", "", ""

        gene_hits = [x for x in anns
                     if (x.get("gene") or "").strip() == query_id]
        hit, match_type, matched_ec, quality = pick(gene_hits, "gene+EC")
        if hit is None and not gene_hits:
            hit, match_type, matched_ec, quality = pick(anns, "EC-only")

        if not hit:
            if quality in ("evalue", "pident", "qcov", "scov",
                           "missing_quality", "annotation_level"):
                action = "low_quality"
            elif gene_hits:
                action = "gene_ec_mismatch"
            else:
                action = "no_annotation_hit"
            audit.append(dict(base, annotation_source="", annotation_hit="",
                              match_type=match_type, quality=quality,
                              action=action))
            continue
        row = dict(base, annotation_source=hit.get("source", ""),
                   annotation_hit=matched_ec,
                   match_type=match_type, quality=quality,
                   action="promote" if auto_promote else "candidate")
        candidates.append(row)
        audit.append(row)

    # Annotation hits whose EC has no row at all: needs R7 template.
    table_ecs = [r.get("ec", "") for r in rows]
    table_genes = {_query_id(r) for r in rows}
    without_row = []
    without_ec = 0
    for x in anns:
        ec = (x.get("ec") or "").strip()
        gene = (x.get("gene") or "").strip()
        if not ec or ec == "-":
            without_ec += 1
            continue
        found = any(_match_ec(t, ec) for t in table_ecs) if ec else (gene in table_genes)
        if not found:
            without_row.append({
                "gene": gene, "ec": ec, "ko": x.get("ko", ""),
                "source": x.get("source", ""),
                "function": x.get("function", ""),
                "note": "no table row; needs R7 reaction template",
            })

    for name, data, cols in (
        ("pre_draft_candidates.tsv", candidates, header),
        ("pre_draft_audit.tsv", audit, header),
    ):
        with (d / name).open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols, delimiter="\t")
            w.writeheader()
            for c in data:
                w.writerow(c)
    if without_row:
        with (d / "pre_draft_annotations_without_row.tsv").open(
                "w", encoding="utf-8", newline="") as f:
            cols = ["gene", "ec", "ko", "source", "function", "note"]
            w = csv.DictWriter(f, fieldnames=cols, delimiter="\t")
            w.writeheader()
            for c in without_row:
                w.writerow(c)

    selected = [c for c in candidates if not only_rxns or c["rxn"] in only_rxns]
    # Promote only the best table row per reaction; otherwise duplicate homolog
    # rows inflate the table by thousands.
    best_by_rxn = {}
    for c in selected:
        try:
            bits = float(c.get("bitscore") or 0)
        except ValueError:
            bits = 0.0
        old = best_by_rxn.get(c["rxn"])
        if old is None or bits > old[0]:
            best_by_rxn[c["rxn"]] = (bits, c)
    selected = [c for _, c in best_by_rxn.values()]

    promoted = 0
    if auto_promote and selected:
        backup = table.with_name(table.name + f".bak_predraft_{time.strftime('%Y%m%d_%H%M%S')}")
        shutil.copy2(table, backup)
        keys = {int(c["row_index"]) for c in selected}
        for idx, r in enumerate(rows):
            if idx not in keys:
                continue
            r["status"] = "good_blast"
            try:
                r["bitscore"] = f"{max(float(r.get('bitscore') or 0), threshold):g}"
            except ValueError:
                r["bitscore"] = f"{threshold:g}"
            promoted += 1
        lines = comments + ["\t".join(fields)]
        lines += ["\t".join(r.get(c, "") for c in fields) for r in rows]
        table.write_text("\n".join(lines) + "\n", encoding="utf-8")

    report = [
        f"# Pre-draft report: {table.name}",
        "",
        f"- annotations records: {len(anns)}",
        f"- candidate rows: {len(candidates)}",
        f"- candidate reactions: {len(best_by_rxn)}",
        f"- selected for this run: {len(selected)}",
        f"- promoted now: {promoted}",
        f"- low-confidence rows without annotation: {sum(1 for a in audit if a['action'] == 'no_annotation_hit')}",
        f"- gene/EC matched but alignment quality failed: {sum(1 for a in audit if a['action'] == 'low_quality')}",
        f"- gene matched but row EC incompatible: {sum(1 for a in audit if a['action'] == 'gene_ec_mismatch')}",
        f"- annotation hits without a table row (EC only): {len(without_row)}",
        f"- annotation records without EC (KO-only, cannot map to a reaction): {without_ec}",
        "",
        "## Promote candidates (status + bitscore)",
        "",
        "| rxn | query_id | EC | name | old status | old bitscore | source |",
        "|---|---|---|---|---|---|---|",
    ]
    for c in candidates[:20]:
        report.append(f"| {c['rxn']} | {c['query_id']} | {c['ec']} | {c['name']} | {c['status']} | {c['bitscore']} | {c['annotation_source']} |")
    if without_row:
        report += ["", "## Annotation hits without a table row (needs R7 template)", "",
                   "| gene | EC | KO | source | function |", "|---|---|---|---|---|"]
        for c in without_row[:20]:
            report.append(f"| {c['gene']} | {c['ec']} | {c['ko']} | {c['source']} | {c['function']} |")
    report += ["", "## How to apply", "",
               "```bash",
               "gemflow pre-draft RUN_ID --apply   # promote candidates in this table",
               "# or configure auto_promote=true before the pre-draft stage",
               "```", ""]
    (d / "pre_draft_report.md").write_text("\n".join(report), encoding="utf-8")

    with (d / "pre_draft.log").open("a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%F %T')}] table={table.name} annotations={len(anns)} "
                f"candidates={len(candidates)} reactions={len(best_by_rxn)} "
                f"promoted={promoted} without_row={len(without_row)} "
                f"without_ec={without_ec} auto_promote={auto_promote}\n")

    return {"table": str(table), "annotations": len(anns),
            "candidates": len(candidates), "candidate_reactions": len(best_by_rxn),
            "selected": len(selected), "promoted": promoted,
            "no_annotation_hit": sum(1 for a in audit if a["action"] == "no_annotation_hit"),
            "low_quality": sum(1 for a in audit if a["action"] == "low_quality"),
            "gene_ec_mismatch": sum(1 for a in audit if a["action"] == "gene_ec_mismatch"),
            "annotations_without_row": len(without_row),
            "annotations_without_ec": without_ec,
            "report": str(d / "pre_draft_report.md")}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--auto-promote", type=int, default=0)
    ap.add_argument("--threshold", type=float, default=200.0)
    ap.add_argument("--only-rxn", default="")
    a = ap.parse_args()
    only = {x.strip() for x in a.only_rxn.split(",") if x.strip()} or None
    res = run(a.run_dir, a.auto_promote, a.threshold, only)
    print(f"pre-draft: candidates={res['candidates']} promoted={res['promoted']} "
          f"without_row={res['annotations_without_row']}")
    return 0 if not res.get("error") else 1


if __name__ == "__main__":
    raise SystemExit(main())
