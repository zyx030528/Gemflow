#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Essential-gene matrix across strains, with every reaction they catalyse.

Outputs 3 sheets:
  A_core_essential   genes essential in ALL strains (+ their reactions)
  B_matrix           gene x strain presence matrix (1/0), sorted by n_strains
  C_detail           every essential gene of every strain + every reaction

If knockout_essential.json lacks the gene list, single-gene deletions are
recomputed with cobra (slower but exact).

Usage:
  python essential_matrix.py --runs ~/gemflow_runs --out ~/SMX/essential_matrix.xlsx
"""
import argparse
import csv
import json
import os
import sys

import cobra

STRAINS = [("smx_H8-17A", "H8-17A"), ("smx_WA", "WA"),
           ("smx_H5-30", "H5-30"), ("smx_H4-13", "H4-13"),
           ("smx_H8-17B_cov20", "H8-17B")]


def get_essential(model, run_dir):
    p = os.path.join(run_dir, "analysis", "knockout_essential.json")
    if os.path.exists(p):
        d = json.load(open(p, encoding="utf-8"))
        for key in ("essential", "essential_genes", "genes"):
            if isinstance(d.get(key), list) and d[key]:
                out = []
                for e in d[key]:
                    if isinstance(e, str):
                        out.append({"gene": e, "reactions": []})
                    else:
                        out.append({"gene": e.get("gene") or e.get("id"),
                                    "reactions": [r.get("id") if isinstance(r, dict) else r
                                                  for r in e.get("reactions", [])]})
                return out, "json"
    # recompute
    from cobra.flux_analysis import single_gene_deletion
    res = single_gene_deletion(model)
    wt = model.slim_optimize() or 0.0
    out = []
    for idx, row in res.iterrows():
        g = row["ids"]
        g = g[0] if isinstance(g, (list, tuple, set)) else g
        gr = row["growth"]
        try:
            gr = float(gr)
        except (TypeError, ValueError):
            gr = 0.0
        if gr < max(1e-6, 0.01 * wt):
            out.append({"gene": str(g), "reactions": []})
    return out, "recomputed"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default=os.path.expanduser("~/gemflow_runs"))
    ap.add_argument("--out", default="essential_matrix.xlsx")
    a = ap.parse_args()

    per = {}
    detail = []
    for rid, short in STRAINS:
        d = os.path.join(a.runs, rid)
        mp = os.path.join(d, "model.xml")
        if not os.path.exists(mp):
            print("skip", rid, file=sys.stderr)
            continue
        m = cobra.io.read_sbml_model(mp)
        genes, how = get_essential(m, d)
        print(f"{short}: {len(genes)} essential ({how})", file=sys.stderr)
        per[short] = set()
        for e in genes:
            gid = e["gene"]
            per[short].add(gid)
            rids = e["reactions"]
            if not rids and gid in m.genes:
                rids = [r.id for r in m.genes.get_by_id(gid).reactions]
            names = {r.id: (r.name or "") for r in m.reactions}
            for rid_ in rids:
                detail.append({
                    "菌株": short, "基因": gid,
                    "基因名": (m.genes.get_by_id(gid).name or "") if gid in m.genes else "",
                    "反应": rid_, "反应名": names.get(rid_, ""),
                })
            if not rids:
                detail.append({"菌株": short, "基因": gid, "基因名": "",
                               "反应": "(无关联反应)", "反应名": ""})

    allg = sorted(set().union(*per.values())) if per else []
    core = [g for g in allg if all(g in s for s in per.values())]

    # 基因 -> 反应/反应名（用于 B_matrix 展示）
    rx_of_gene = {}
    name_of_rx = {}
    for d in detail:
        if d["反应"].startswith("("):
            continue
        rx_of_gene.setdefault(d["基因"], set()).add(d["反应"])
        name_of_rx.setdefault(d["反应"], d["反应名"])

    matrix = []
    for g in sorted(allg, key=lambda x: -sum(1 for s in per.values() if x in s)):
        rxs = sorted(rx_of_gene.get(g, []))
        row = {
            "基因": g, "株数": sum(1 for s in per.values() if g in s),
            "反应数": len(rxs),
            "反应": ";".join(rxs)[:200],
            "反应名": ";".join(name_of_rx.get(r, "") for r in rxs)[:300],
        }
        for _, short in STRAINS:
            row[short] = 1 if g in per.get(short, set()) else 0
        matrix.append(row)

    # 基因 ID 是各株自己的 locus tag，不可跨株求交集；
    # 改为按"必需反应"求交集（同一 ModelSEED/gapseq 反应 ID 才可比）。
    rx_per = {}
    rx_name = {}
    rx_gene = {}
    for d in detail:
        if d["反应"].startswith("("):
            continue
        rx_per.setdefault(d["菌株"], set()).add(d["反应"])
        rx_name.setdefault(d["反应"], d["反应名"])
        rx_gene.setdefault(d["反应"], {}).setdefault(d["菌株"], []).append(d["基因"])
    core_rx = sorted(set.intersection(*rx_per.values())) if rx_per else []

    core_rows = []
    for rx in core_rx:
        gs = rx_gene.get(rx, {})
        core_rows.append({
            "反应": rx,
            "反应名": rx_name.get(rx, ""),
            "株数": len(gs),
            **{short: ";".join(gs.get(short, [])) for _, short in STRAINS},
        })

    sheets = {"A_core_essential_rx": core_rows, "B_matrix": matrix,
              "C_detail": detail}
    try:
        from openpyxl import Workbook
        wb = Workbook()
        wb.remove(wb.active)
        for name, rows in sheets.items():
            ws = wb.create_sheet(name)
            if rows:
                hdr = list(rows[0].keys())
                ws.append(hdr)
                for r in rows:
                    ws.append([r.get(h, "") for h in hdr])
        wb.save(a.out)
        print("saved ->", a.out, file=sys.stderr)
    except ImportError:
        for name, rows in sheets.items():
            p = os.path.splitext(a.out)[0] + "_" + name + ".csv"
            if not rows:
                continue
            with open(p, "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()),
                                   delimiter=",")
                w.writeheader()
                w.writerows(rows)
            print("saved ->", p, file=sys.stderr)


if __name__ == "__main__":
    main()
