#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Collect 5-strain SMX simulation results into one Excel workbook.

Reads per-strain run dirs and the SMX cometabolism TSVs, writes:
  01_overview      strain, species, genes, reactions, growth on acetate, #C sources
  02_carbon        carbon-source matrix (rows = substrates, cols = strains)
  03_smx           SMX conversion under each co-substrate
  04_essential     gene-essentiality counts + core essential genes
  05_validation    which predictions need wet-lab validation + method

Usage (on server, from ~/gemflow-skill):
  python scripts/make_5strain_summary.py --runs ~/gemflow_runs \
      --smx ~/SMX --out ~/SMX/SMX_5strain_summary.xlsx
Falls back to CSV files if openpyxl is unavailable.
"""
import argparse
import csv
import json
import os
import sys

import cobra

STRAINS = [
    ("smx_H8-17A", "H8-17A", "Achromobacter anxifer", "5 contigs, 6.97 Mb"),
    ("smx_WA", "WA", "Acinetobacter tandoii", "6 contigs"),
    ("smx_H5-30", "H5-30", "Pseudomonas sp.", "40 contigs"),
    ("smx_H4-13", "H4-13", "Comamonas tsuruhatensis", "456 contigs (fragmented)"),
    ("smx_H8-17B_cov20", "H8-17B", "Stagnimonas sp.", "cov20 filtered"),
]

CNAME = {
    "cpd00027": "D-葡萄糖", "cpd00082": "D-果糖", "cpd00138": "D-甘露糖",
    "cpd00108": "D-半乳糖", "cpd00076": "蔗糖", "cpd00154": "D-木糖",
    "cpd00121": "D-核糖", "cpd00100": "甘油", "cpd00029": "乙酸(钠)",
    "cpd00036": "琥珀酸", "cpd00106": "富马酸", "cpd00130": "苹果酸",
    "cpd00137": "柠檬酸", "cpd00024": "2-酮戊二酸", "cpd00222": "葡萄糖酸",
    "cpd00141": "丙酸", "cpd00020": "丙酮酸", "cpd00159": "乳酸",
    "cpd00047": "甲酸", "cpd00363": "乙醇", "cpd00023": "谷氨酸",
    "cpd00041": "天冬氨酸", "cpd00035": "丙氨酸", "cpd00051": "精氨酸",
    "cpd00107": "亮氨酸", "cpd00156": "缬氨酸", "cpd00065": "色氨酸",
    "cpd00069": "酪氨酸", "cpd00322": "异亮氨酸", "cpd00066": "苯丙氨酸",
}


def read_tsv(p):
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default=os.path.expanduser("~/gemflow_runs"))
    ap.add_argument("--smx", default=os.path.expanduser("~/SMX"))
    ap.add_argument("--out", default="SMX_5strain_summary.xlsx")
    a = ap.parse_args()

    overview, matrix, smx_rows, ess_rows, all_ess = [], {}, [], [], {}
    order = [cpd for cpd in CNAME]

    for rid, short, species, note in STRAINS:
        d = os.path.join(a.runs, rid)
        model_p = os.path.join(d, "model.xml")
        if not os.path.exists(model_p):
            print("missing model:", model_p, file=sys.stderr)
            continue
        m = cobra.io.read_sbml_model(model_p)
        g = m.slim_optimize() or 0.0

        # 30-substrate panel comes from the *_screen_full.tsv files
        scr = read_tsv(os.path.join(a.smx, "%s_screen_full.tsv" % short))
        if not scr:                      # fallback: run's own analysis dir
            scr = read_tsv(os.path.join(d, "analysis", "substrate_screen.tsv"))
        grow = {}
        for r in scr:
            key = r.get("substrate") or r.get("cpd") or ""
            val = r.get("growth") or r.get("mu") or 0
            try:
                grow[key] = float(val)
            except (TypeError, ValueError):
                grow[key] = 0.0
        n_grow = sum(1 for v in grow.values() if v > 1e-6)
        for cpd in order:
            matrix.setdefault(cpd, {})[short] = (
                ("%.3f" % grow[cpd]) if grow.get(cpd, 0) > 1e-6 else "不长")

        ko_p = os.path.join(d, "analysis", "knockout_essential.json")
        n_ess = ""
        if os.path.exists(ko_p):
            ko = json.load(open(ko_p, encoding="utf-8"))
            n_ess = ko.get("n_essential", "")
            for e in ko.get("essential", []):
                all_ess.setdefault(e["gene"], []).append(short)

        overview.append({
            "run_id": rid, "菌株": short, "物种": species, "组装": note,
            "基因数": len(m.genes), "反应数": len(m.reactions),
            "乙酸生长率": round(g, 4), "能利用碳源数": "%d/30" % n_grow,
            "必需基因数": n_ess,
        })

        s = read_tsv(os.path.join(a.smx, "%s_smx_comed_lumped.tsv" % short))
        for r in s:
            smx_rows.append({
                "菌株": short,
                "共底物": CNAME.get(r["substrate"], r["substrate"]),
                "生长率": r.get("growth", ""),
                "SMX转化": r.get("smx_comed") or r.get("smx_cometabolic") or "",
                "判定": r.get("verdict", ""),
            })

    core = [g for g, ss in all_ess.items() if len(set(ss)) == 5]
    ess_rows.append({"指标": "五株共有必需基因数", "值": len(core)})
    ess_rows.append({"指标": "并集必需基因数", "值": len(all_ess)})
    for i, g in enumerate(core[:20], 1):
        ess_rows.append({"指标": "core_essential_%02d" % i, "值": g})

    val = [
        {"预测": "SMX 单独不能支持生长",
         "实验": "SMX 无机盐培养基，测 OD600/细胞数",
         "判据": "与含碳源对照相比无生长"},
        {"预测": "SMX 可被共代谢转化为 AM5I + THB",
         "实验": "LC-MS/MS 测 SMX(254.1→156.1) 与 THB(125.0)",
         "判据": "SMX 下降、THB 上升"},
        {"预测": "有机酸（乙酸/丙酮酸）>> 糖类 驱动 SMX 转化",
         "实验": "乙酸 vs 葡萄糖 vs 丙酮酸 + SMX，测降解速率",
         "判据": "乙酸/丙酮酸组显著快于葡萄糖组"},
        {"预测": "缺 HDO 的菌株 THB 积累、不能矿化",
         "实验": "THB 时间曲线 + 14C/矿化率（可选）",
         "判据": "THB 不下降"},
        {"预测": "必需基因数（各株）",
         "实验": "转座子文库/单基因敲除（TraDIS）",
         "判据": "敲除后生长显著下降"},
        {"预测": "碳源利用谱（26/23/27/25/22 种）",
         "实验": "Biolog PM1/PM2 或单一碳源生长实验",
         "判据": "与预测一致率"},
    ]

    # SMX fold-change (acetate / glucose) -- the only cross-strain metric
    fold = []
    for rid, short, species, note in STRAINS:
        d = {r["共底物"]: r for r in smx_rows if r["菌株"] == short}

        def num(k):
            try:
                return float(d.get(k, {}).get("SMX转化") or 0)
            except (TypeError, ValueError):
                return 0.0

        ac, gl = num("乙酸(钠)"), num("D-葡萄糖")
        fold.append({
            "菌株": short,
            "乙酸": round(ac, 4) if ac else "",
            "葡萄糖": round(gl, 4) if gl else "",
            "倍数(乙酸/葡萄糖)": round(ac / gl, 1) if gl > 0 else "",
            "类型": ("可自供能" if gl > 0 and ac / gl >= 10
                     else "仅共代谢" if gl > 0 else "待补"),
        })

    def write_csv(name, rows, header=None):
        p = os.path.splitext(a.out)[0] + "_" + name + ".csv"
        if not rows:
            return p
        hdr = header or list(rows[0].keys())
        with open(p, "w", newline="", encoding="utf-8-sig") as fh:
            # comma-delimited so Excel opens it in columns
            w = csv.DictWriter(fh, fieldnames=hdr, delimiter=",",
                               extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        return p

    sheets = {
        "01_overview": overview,
        "02_carbon": [{"碳源": CNAME[c], "cpd": c,
                       **{s[1]: matrix.get(c, {}).get(s[1], "待测")
                          for s in STRAINS}}
                      for c in order],
        "03_smx": smx_rows,
        "04_essential": ess_rows,
        "05_validation": val,
        "06_smx_fold": fold,
    }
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
            print("saved ->", write_csv(name, rows), file=sys.stderr)


if __name__ == "__main__":
    main()
