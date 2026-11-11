#!/usr/bin/env python3
"""Pre-draft audit: gapseq table rows vs annotation evidence.

Runs between find-transport and draft (stdlib only, so it works in the gapseq
env). It never invents a reaction: it only promotes existing table rows whose
status is bad_blast/no_blast when eggNOG/InterPro evidence matches their EC or
gene id. With --auto-promote 0 it only writes pre_draft_candidates.tsv.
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--auto-promote", type=int, default=0)
    ap.add_argument("--threshold", type=float, default=200.0)
    a = ap.parse_args()
    d = Path(a.run_dir)
    tables = sorted(d.glob("*-all-Reactions.tbl"))
    if not tables:
        print("no all-Reactions.tbl; skip")
        return 0
    table = tables[0]
    anns = read_tsv(d / "annotations.tsv")
    comments, fields, rows = read_table(table)
    if not rows:
        print("empty table; skip")
        return 0
    header = ["pathway", "rxn", "name", "ec", "qseqid", "status", "bitscore",
              "annotation_source", "annotation_hit", "action"]
    candidates = []
    audit = []
    for r in rows:
        status = (r.get("status") or "").strip()
        if status not in ("bad_blast", "no_blast"):
            continue
        try:
            bits = float(r.get("bitscore") or 0)
        except ValueError:
            bits = 0.0
        if bits >= a.threshold:
            continue
        hit = None
        for x in anns:
            ec = (x.get("ec") or "").strip()
            gene = (x.get("gene") or "").strip()
            if ec and (r.get("ec") or "").startswith(ec):
                hit = x
                break
            if gene and gene == (r.get("qseqid") or "").strip():
                hit = x
                break
        base = {
            "pathway": r.get("pathway", ""), "rxn": r.get("rxn", ""),
            "name": r.get("name", ""), "ec": r.get("ec", ""),
            "qseqid": r.get("qseqid", ""), "status": status,
            "bitscore": r.get("bitscore", ""),
        }
        if not hit:
            audit.append(dict(base, annotation_source="", annotation_hit="",
                              action="no_annotation_hit"))
            continue
        row = dict(base, annotation_source=hit.get("source", ""),
                   annotation_hit=hit.get("ec", "") or hit.get("gene", ""),
                   action="promote" if a.auto_promote else "candidate")
        candidates.append(row)
        audit.append(row)
    for name, data in (("pre_draft_candidates.tsv", candidates),
                       ("pre_draft_audit.tsv", audit)):
        out = d / name
        with out.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=header, delimiter="\t")
            w.writeheader()
            for c in data:
                w.writerow(c)

    log = d / "pre_draft.log"
    with log.open("a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%F %T')}] table={table.name} annotations={len(anns)} "
                f"candidates={len(candidates)} auto_promote={a.auto_promote}\n")

    if a.auto_promote and candidates:
        backup = table.with_name(table.name + f".bak_predraft_{time.strftime('%Y%m%d_%H%M%S')}")
        shutil.copy2(table, backup)
        rxns = {c["rxn"] for c in candidates}
        for r in rows:
            if r.get("rxn") not in rxns:
                continue
            r["status"] = "good_blast"
            try:
                r["bitscore"] = f"{max(float(r.get('bitscore') or 0), a.threshold):g}"
            except ValueError:
                r["bitscore"] = f"{a.threshold:g}"
        lines = comments + ["\t".join(fields)]
        lines += ["\t".join(r.get(c, "") for c in fields) for r in rows]
        table.write_text("\n".join(lines) + "\n", encoding="utf-8")
        with log.open("a", encoding="utf-8") as f:
            f.write(f"  promoted {len(candidates)} rows; backup={backup.name}\n")
    print(f"pre-draft: {len(candidates)} candidates, auto_promote={a.auto_promote}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
