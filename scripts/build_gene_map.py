#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build gemflow gene_map.tsv from a KEIO/CGSC name table and a model.

usage: build_gene_map.py NAME_TABLE.tsv MODEL.xml [OUT.tsv]

NAME_TABLE.tsv:  bnumber<TAB>gene_name   (one per line, # comments ok)
MODEL.xml:       the gapseq model (gene ids/names used for matching)
OUT.tsv:         gene_id<TAB>name        (input for gemflow apply-facts --gene-map)
"""
import argparse
import sys
from pathlib import Path


def _model_genes(model_path: str) -> dict[str, str]:
    import cobra
    m = cobra.io.read_sbml_model(model_path)
    out = {}
    for g in m.genes:
        key = (g.name or "").strip().lower()
        if key:
            out.setdefault(key, g.id)
    for g in m.genes:
        out.setdefault(g.id.strip().lower(), g.id)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("name_table")
    ap.add_argument("model")
    ap.add_argument("out", nargs="?", default="gene_map.tsv")
    a = ap.parse_args()

    table = Path(a.name_table)
    if not table.exists():
        print(f"name table not found: {table}", file=sys.stderr)
        return 1
    genes = _model_genes(a.model)

    rows, matched, unmatched = [], 0, 0
    for line in table.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        bnum, name = parts[0].strip(), parts[1].strip()
        gid = genes.get(name.lower())
        if gid:
            rows.append(f"{gid}\t{name}")
            matched += 1
        else:
            unmatched += 1
            rows.append(f"# unmatched: {bnum}\t{name}")

    Path(a.out).write_text("\n".join(rows) + "\n", encoding="utf-8")
    print(f"matched={matched} unmatched={unmatched} -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
