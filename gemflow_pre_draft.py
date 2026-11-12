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


def _match_ec(table_ec: str, ann_ec: str) -> bool:
    """Exact EC match only.

    Prefix matching made '1.1.1' match every '1.1.1.x' dehydrogenase and
    promoted thousands of decoy rows. Require the same complete EC number.
    """
    table_ec = (table_ec or "").strip()
    ann_ec = (ann_ec or "").strip()
    if not table_ec or not ann_ec or table_ec == "-" or ann_ec == "-":
        return False
    return table_ec == ann_ec


def _query_id(row: dict) -> str:
    """gapseq's qseqid is the BLAST subject; the genome protein is stitle[0]."""
    stitle = (row.get("stitle") or "").strip()
    return stitle.split(maxsplit=1)[0] if stitle else ""


def run(run_dir: str | Path, auto_promote: int = 0, threshold: float = 200.0,
        only_rxns: set[str] | None = None) -> dict:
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
              "action", "row_index"]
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
        # A gene match alone is too broad: the table row's EC must also be
        # compatible with the annotation's EC. Otherwise one gene promotes
        # every reaction row it happens to hit.
        hit = None
        match_type = ""
        gene_hits = [x for x in anns
                     if (x.get("gene") or "").strip() == query_id]
        for x in gene_hits:
            if _match_ec(row_ec, x.get("ec", "")):
                hit = x
                match_type = "gene+EC"
                break
        if hit is None and not gene_hits:
            for x in anns:
                if _match_ec(row_ec, x.get("ec", "")):
                    hit = x
                    match_type = "EC-only"
                    break
        base = {
            "pathway": r.get("pathway", ""), "rxn": r.get("rxn", ""),
            "name": r.get("name", ""), "ec": row_ec,
            "qseqid": r.get("qseqid", ""), "query_id": query_id,
            "status": status, "bitscore": r.get("bitscore", ""),
            "row_index": row_index,
        }
        if not hit:
            action = "gene_ec_mismatch" if gene_hits else "no_annotation_hit"
            audit.append(dict(base, annotation_source="", annotation_hit="",
                              match_type="", action=action))
            continue
        row = dict(base, annotation_source=hit.get("source", ""),
                   annotation_hit=hit.get("ec", "") or hit.get("gene", ""),
                   match_type=match_type,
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
