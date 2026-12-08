#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow benchmark —— gemflow 自动重建 vs BiGG iML1515，同一份金标准打分。

底物利用（唯一碳源）+ 营养缺陷（drop-one）+ 生长率（M9-葡萄糖）。
培养基：先全关交换 → 显式开无机物（ModelSEED + BiGG 双命名空间）→ 开碳源。
"""
import argparse
import json
import os
from pathlib import Path

import cobra

AMINO = ["cpd00035", "cpd00051", "cpd00132", "cpd00041", "cpd00084",
         "cpd00053", "cpd00023", "cpd00033", "cpd00119", "cpd00322",
         "cpd00107", "cpd00039", "cpd00060", "cpd00066", "cpd00129",
         "cpd00054", "cpd00161", "cpd00065", "cpd00069", "cpd00156"]

# 无机物（ModelSEED cpd + BiGG 双命名空间），含 CO2 与血红素
INORGANIC = {
    # ModelSEED
    "cpd00001", "cpd00007", "cpd00011", "cpd00013", "cpd00009", "cpd00048",
    "cpd00067", "cpd00030", "cpd00034", "cpd00149", "cpd00244", "cpd00058",
    "cpd00063", "cpd00099", "cpd00205", "cpd00254", "cpd00971", "cpd10515",
    "cpd10516", "cpd00239", "cpd00028",
    # BiGG
    "h2o", "o2", "co2", "nh4", "pi", "so4", "h", "k", "mg2", "ca2", "cl",
    "fe2", "fe3", "mn2", "zn2", "cu2", "cobalt2", "ni2", "na1", "heme",
    "mobd", "so3", "h2s", "sel", "tungs", "slnt",
}

# 兜底 BiGG 氨基酸/葡萄糖映射（MetaNetX 缺项时用）
BIGG_AA = {"cpd00035": "ala__L", "cpd00051": "arg__L", "cpd00132": "asn__L",
           "cpd00041": "asp__L", "cpd00084": "cys__L", "cpd00053": "gln__L",
           "cpd00023": "glu__L", "cpd00033": "gly", "cpd00119": "his__L",
           "cpd00322": "ile__L", "cpd00107": "leu__L", "cpd00039": "lys__L",
           "cpd00060": "met__L", "cpd00066": "phe__L", "cpd00129": "pro__L",
           "cpd00054": "ser__L", "cpd00161": "thr__L", "cpd00065": "trp__L",
           "cpd00069": "tyr__L", "cpd00156": "val__L"}
BIGG_GLUCOSE = "glc__D"
# 底物碳源 cpd → BiGG 兜底（MetaNetX 缺项时用）
BIGG_SUBSTRATE = {
    "cpd00027": "glc__D", "cpd00082": "fru", "cpd00138": "man",
    "cpd00108": "gal", "cpd00100": "glyc", "cpd00029": "ac",
    "cpd00020": "pyr", "cpd00036": "succ", "cpd00222": "glcn",
    "cpd00154": "xyl__D", "cpd00076": "sucr", "cpd00137": "cit",
}
BIGG_CPD = {**BIGG_AA, **BIGG_SUBSTRATE}


def build_cpd_to_bigg(xref_dir):
    p = Path(xref_dir) / "chem_xref.tsv"
    if not p.exists():
        return {}
    seed_to_mnx, mnx_to_bigg = {}, {}
    with p.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("#"):
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 2:
                continue
            xref, mnx = parts[0], parts[1]
            if xref.startswith("seed.compound:"):
                seed_to_mnx[xref[len("seed.compound:"):]] = mnx
            elif xref.startswith("bigg:"):
                mnx_to_bigg.setdefault(mnx, []).append(xref[len("bigg:"):])
    return {c: mnx_to_bigg[m][0] for c, m in seed_to_mnx.items()
            if m in mnx_to_bigg}


def read_gold(path):
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if not line or line.startswith("#") or line.startswith("condition"):
                continue
            parts = line.split("\t")
            if len(parts) >= 2:
                out[parts[0]] = int(parts[1])
    return out


def _open_ex(m, base_id, lb=-10.0):
    for r in m.reactions:
        if r.id.startswith("EX_") and len(r.metabolites) == 1:
            if next(iter(r.metabolites)).id.rsplit("_", 1)[0] == base_id:
                r.bounds = (lb, 1000.0)
                return True
    return False


def _reset_medium(m, open_bases=()):
    """关含碳交换，但显式保留无机物/辅因子（INORGANIC），再开指定碳源。"""
    for r in m.reactions:
        if r.id.startswith("EX_") and len(r.metabolites) == 1:
            mm = next(iter(r.metabolites))
            base = mm.id.rsplit("_", 1)[0]
            if base in INORGANIC:
                continue
            if "C" in (mm.formula or ""):
                r.bounds = (0.0, 1000.0)
    for base in open_bases:
        if base:
            _open_ex(m, base, lb=-10.0)


def _growth(m):
    try:
        sol = m.optimize()
        return float(sol.objective_value) if sol.status == "optimal" else 0.0
    except Exception:
        return 0.0


def sole_carbon(model, base_id):
    m = model.copy()
    _reset_medium(m, open_bases=[base_id])
    return _growth(m)


def drop_one(model, carbon_base, amino_bases):
    def grow_without(exclude):
        m = model.copy()
        bases = [carbon_base] + [a for a in amino_bases if a != exclude]
        _reset_medium(m, open_bases=bases)
        return _growth(m)

    base = grow_without(None)
    out = {}
    for a in amino_bases:
        g = grow_without(a)
        out[a] = 0 if (g > 0.05 * base if base > 1e-6 else g > 1e-6) else 1
    return out


def metrics(gold, pred):
    tp = fp = tn = fn = 0
    for k, g in gold.items():
        p = pred.get(k, 0)
        if g == 1 and p == 1:
            tp += 1
        elif g == 1 and p == 0:
            fn += 1
        elif g == 0 and p == 1:
            fp += 1
        else:
            tn += 1
    n = tp + fp + tn + fn
    acc = (tp + tn) / n if n else 0.0
    d = (tp + fp) * (tp + fn) * (tn + fp) * (tn + fn)
    mcc = (tp * tn - fp * fn) / (d ** 0.5) if d else 0.0
    f1 = 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else 0.0
    return {"TP": tp, "FP": fp, "TN": tn, "FN": fn,
            "acc": round(acc, 3), "mcc": round(mcc, 3), "f1": round(f1, 3)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gemflow", required=True)      # B 层（校正后 model_B.xml）
    ap.add_argument("--gemflow-a", default="")       # A 层（裸 gapseq model_A.xml，可选）
    ap.add_argument("--iml1515", required=True)
    ap.add_argument("--gold-aux", required=True)
    ap.add_argument("--gold-sub", required=True)
    ap.add_argument("--xref-dir", default=os.path.expanduser("~/gemflow-data/metanetx"))
    ap.add_argument("--out", default="benchmark")
    a = ap.parse_args()

    gm = cobra.io.read_sbml_model(a.gemflow)
    ga = cobra.io.read_sbml_model(a.gemflow_a) if a.gemflow_a else None
    im = cobra.io.read_sbml_model(a.iml1515)
    c2b = build_cpd_to_bigg(a.xref_dir)

    os.makedirs(a.out, exist_ok=True)
    res = {"substrate": {}, "auxotrophy": {}, "growth": {}}
    g_sub = read_gold(a.gold_sub)
    g_aux = read_gold(a.gold_aux)

    # iML1515 侧：cpd → BiGG（硬编码兜底优先，MetaNetX 补齐其余）
    def to_bigg(cpd):
        return BIGG_CPD.get(cpd) or c2b.get(cpd) or cpd

    models = [("gemflow-B", gm, False)]
    if ga is not None:
        models.insert(0, ("gemflow-A", ga, False))
    models.append(("iML1515", im, True))
    for name, model, is_bigg in models:
        gluc = BIGG_GLUCOSE if is_bigg else "cpd00027"
        aminos = [to_bigg(c) if is_bigg else c for c in AMINO]

        pred = {}
        for c in g_sub:
            base = to_bigg(c) if is_bigg else c
            pred[c] = 1 if sole_carbon(model, base) > 1e-6 else 0
        res["substrate"][name] = metrics(g_sub, pred)

        pred_aux_by_met = drop_one(model, gluc, aminos)
        pred_aux = {c: pred_aux_by_met.get(a, 0) for c, a in zip(AMINO, aminos)}
        res["auxotrophy"][name] = metrics(g_aux, pred_aux)

        res["growth"][name] = round(sole_carbon(model, gluc), 4)

    res["growth"]["measured"] = 0.7

    out_json = os.path.join(a.out, "benchmark.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    print("saved ->", out_json)


if __name__ == "__main__":
    main()
