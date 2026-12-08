#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow 基因必需性 benchmark —— KEIO vs 单基因敲除（手动敲除版，可靠）。

用法同 benchmark_essentiality.py，但 essentiality 用手动 knockout 循环。
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

import cobra

INORGANIC = {
    "cpd00001", "cpd00007", "cpd00011", "cpd00013", "cpd00009", "cpd00048",
    "cpd00067", "cpd00030", "cpd00034", "cpd00149", "cpd00244", "cpd00058",
    "cpd00063", "cpd00099", "cpd00205", "cpd00254", "cpd00971", "cpd10515",
    "cpd10516", "cpd00239", "cpd00028",
    "h2o", "o2", "co2", "nh4", "pi", "so4", "h", "k", "mg2", "ca2", "cl",
    "fe2", "fe3", "mn2", "zn2", "cu2", "cobalt2", "ni2", "na1", "heme",
    "mobd", "so3", "h2s", "sel", "tungs", "slnt",
}


def set_glucose_medium(m):
    for r in m.reactions:
        if r.id.startswith("EX_") and len(r.metabolites) == 1:
            mm = next(iter(r.metabolites))
            base = mm.id.rsplit("_", 1)[0]
            if base in INORGANIC:
                continue
            if "C" in (mm.formula or ""):
                r.bounds = (0.0, 1000.0)
    for r in m.reactions:
        if r.id.startswith("EX_") and len(r.metabolites) == 1:
            if next(iter(r.metabolites)).id.rsplit("_", 1)[0] in ("cpd00027", "glc__D"):
                r.bounds = (-10.0, 1000.0)


def parse_gff(path):
    out = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("#"):
                continue
            c = line.rstrip("\n").split("\t")
            if len(c) < 9 or c[2] != "gene":
                continue
            m = re.search(r"(?:ID=gene-|locus_tag=)(b\d+)", c[8])
            if m:
                out[m.group(1)] = (int(c[3]), int(c[4]))
    return out


def parse_proteins_faa(path):
    out = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith(">"):
                parts = line[1:].split(" # ")
                orf = parts[0].strip()
                if len(parts) >= 3:
                    try:
                        out[orf] = (int(parts[1]), int(parts[2]))
                    except ValueError:
                        pass
    return out


def map_orf_to_b(orf_coords, b_coords):
    mapping = {}
    for orf, (s, e) in orf_coords.items():
        best_b, best_ov = None, 0
        for b, (bs, be) in b_coords.items():
            ov = min(e, be) - max(s, bs)
            if ov > best_ov:
                best_ov, best_b = ov, b
        if best_b and best_ov > 0:
            mapping[orf] = best_b
    return mapping


def read_gold(path):
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or line.startswith("b_number"):
                continue
            out.append(line.split("\t")[0])
    return out


def essentiality(model, gene_ids):
    """用 single_gene_deletion 快速敲除，返回 {gene_id: essential(1/0)}。"""
    import math
    from cobra.flux_analysis import single_gene_deletion
    m = model.copy()
    set_glucose_medium(m)
    genes = [g for g in gene_ids if g in m.genes]
    if not genes:
        return {}
    df = single_gene_deletion(m, gene_list=genes, method="fba")
    if len(df):
        print(f"[debug] sgd columns={list(df.columns)} index[:3]={list(df.index[:3])} "
              f"ids_row0={repr(df.iloc[0].get('ids'))}")
    out = {}
    for idx, row in df.iterrows():
        ids = row.get("ids")
        if ids and not isinstance(ids, str):
            first = next(iter(ids))
            gid = str(getattr(first, "id", first))
        elif isinstance(ids, str):
            gid = str(ids)
        else:
            gid = str(getattr(idx, "id", idx))
        gv = row.get("growth", 0.0)
        try:
            growth = float(gv)
            if math.isnan(growth):
                growth = 0.0
        except (TypeError, ValueError):
            growth = 0.0
        out[gid] = 1 if growth < 1e-6 else 0
    return out


def metrics(gold_ess, gold_noness, pred_by_gold):
    tp = fp = tn = fn = 0
    for b in gold_ess:
        if b not in pred_by_gold:
            continue
        p = pred_by_gold[b]
        if p == 1:
            tp += 1
        else:
            fn += 1
    for b in gold_noness:
        if b not in pred_by_gold:
            continue
        p = pred_by_gold[b]
        if p == 1:
            fp += 1
        else:
            tn += 1
    n = tp + fp + tn + fn
    acc = (tp + tn) / n if n else 0.0
    sens = tp / (tp + fn) if (tp + fn) else 0.0
    spec = tn / (tn + fp) if (tn + fp) else 0.0
    d = (tp + fp) * (tp + fn) * (tn + fp) * (tn + fn)
    mcc = (tp * tn - fp * fn) / (d ** 0.5) if d else 0.0
    return {"TP": tp, "FP": fp, "TN": tn, "FN": fn, "n_evaluated": n,
            "acc": round(acc, 3), "sens": round(sens, 3),
            "spec": round(spec, 3), "mcc": round(mcc, 3)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gemflow", required=True)
    ap.add_argument("--gemflow-a", default="")
    ap.add_argument("--iml1515", required=True)
    ap.add_argument("--proteins", required=True)
    ap.add_argument("--gff", required=True)
    ap.add_argument("--gold-essential", required=True)
    ap.add_argument("--gold-nonessential", required=True)
    ap.add_argument("--out", default="benchmark")
    a = ap.parse_args()

    g_ess = read_gold(a.gold_essential)
    g_non = read_gold(a.gold_nonessential)
    b2c = parse_gff(a.gff)
    orf2c = parse_proteins_faa(a.proteins)
    orf2b = map_orf_to_b(orf2c, b2c)
    b2orf = {b: o for o, b in orf2b.items()}
    print(f"[mapping] GFF={len(b2c)} proteins={len(orf2c)} mapped={len(orf2b)}")
    print(f"[mapping] ORF->b 样例: {list(orf2b.items())[:5]}")

    res = {}
    # 先 iML1515（基因=b-number）
    im = cobra.io.read_sbml_model(a.iml1515)
    print(f"[debug] iML1515 基因样例: {[g.id for g in list(im.genes)[:5]]}")
    pred_im = essentiality(im, g_ess + g_non)
    res["iML1515"] = metrics(g_ess, g_non, pred_im)
    res["iML1515"]["n_genes_tested"] = len(pred_im)

    # gemflow：ORF ID（点）→ 模型基因 ID（下划线）
    gm = cobra.io.read_sbml_model(a.gemflow)
    print(f"[debug] gemflow 基因样例: {[g.id for g in list(gm.genes)[:5]]}")
    print(f"[debug] ORF ID 样例(proteins.faa): {list(orf2c.keys())[:5]}")

    def orf_to_gene(o):
        return o.replace(".", "_")

    orfs = [b2orf[b] for b in g_ess + g_non if b in b2orf]
    gene_ids = [orf_to_gene(o) for o in orfs]
    pred_gm = essentiality(gm, gene_ids)
    pred_by_gold = {b: pred_gm.get(orf_to_gene(b2orf[b]), 0)
                    for b in g_ess + g_non if b in b2orf}
    res["gemflow-B"] = metrics(g_ess, g_non, pred_by_gold)
    res["gemflow-B"]["n_genes_tested"] = len(pred_gm)

    if a.gemflow_a:
        ga = cobra.io.read_sbml_model(a.gemflow_a)
        pred_ga = essentiality(ga, gene_ids)
        pred_ga_gold = {b: pred_ga.get(orf_to_gene(b2orf[b]), 0)
                        for b in g_ess + g_non if b in b2orf}
        res["gemflow-A"] = metrics(g_ess, g_non, pred_ga_gold)
        res["gemflow-A"]["n_genes_tested"] = len(pred_ga)

    os.makedirs(a.out, exist_ok=True)
    oj = os.path.join(a.out, "essentiality.json")
    with open(oj, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    print("saved ->", oj)


if __name__ == "__main__":
    main()
