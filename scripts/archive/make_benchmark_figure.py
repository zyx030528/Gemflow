#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gapseq/CarveMe-style benchmark figure (radar + confusion + table).

usage (server, ~/gemflow-skill):
  PYTHONPATH=. python scripts/make_benchmark_figure.py RUN_DIR \
      --gold RUN_DIR/gold_substrate.tsv \
      --model-a RUN_DIR/model_A.xml --model-b RUN_DIR/model_curated_02.xml \
      --out RUN_DIR/figures/benchmark.png
"""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import cobra

plt.rcParams.update({"font.size": 10, "axes.spines.top": False,
                     "axes.spines.right": False})
A_COL, B_COL = "#C62828", "#111111"
GREEN, GREY = "#2E7D32", "#ECEFF1"


def predict(model, profile, cpds):
    from gemflow.core.analysis import substrate_screen
    rows = substrate_screen(model, profile,
                            substrates=[{"cpd": c, "name": c} for c in cpds],
                            preserve_medium=True)
    return {r["substrate"]: r["feasible"] == "grows" for r in rows}


def conf(pred, gold, cpds):
    tp = fp = tn = fn = 0
    for c in cpds:
        e, p = gold[c], pred[c]
        tp += e and p; fn += e and not p; fp += (not e) and p; tn += (not e) and (not p)
    n = tp + fp + tn + fn
    prec = tp / (tp + fp) if tp + fp else None
    sens = tp / (tp + fn) if tp + fn else None
    spec = tn / (tn + fp) if tn + fp else None
    f1 = 2 * prec * sens / (prec + sens) if prec and sens else None
    return dict(TP=tp, FP=fp, TN=tn, FN=fn, accuracy=(tp + tn) / n,
                precision=prec or 0, sensitivity=sens or 0,
                specificity=spec or 0, f1=f1 or 0)


def ex_name(model, cpd):
    for r in model.reactions:
        if r.id.startswith("EX_") and len(r.metabolites) == 1:
            m = next(iter(r.metabolites))
            if m.id.split("_")[0] == cpd:
                return m.name or cpd
    return cpd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--gold", required=True)
    ap.add_argument("--model-a", required=True)
    ap.add_argument("--model-b", required=True)
    ap.add_argument("--profile", default="heterotroph_glucose")
    ap.add_argument("--out", default="benchmark.png")
    a = ap.parse_args()

    from gemflow.profiles import load_profile
    prof = load_profile(a.profile)
    gold = {}
    for ln in Path(a.gold).read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if ln and not ln.startswith(("#", "condition")):
            c, e = ln.split()
            gold[c] = e == "1"
    cpds = list(gold)

    mA = cobra.io.read_sbml_model(a.model_a)
    mB = cobra.io.read_sbml_model(a.model_b)
    predA = predict(mA, prof, cpds)
    predB = predict(mB, prof, cpds)
    cA = conf(predA, gold, cpds)
    cB = conf(predB, gold, cpds)

    fig = plt.figure(figsize=(12, 7))
    fig.patch.set_facecolor("white")
    gs = fig.add_gridspec(2, 2, height_ratios=[1, 1.1],
                          left=0.06, right=0.98, top=0.97, bottom=0.06)

    # radar (gapseq-style 5 metrics)
    ax = fig.add_subplot(gs[0, 0], polar=True)
    metrics = ["accuracy", "precision", "sensitivity", "specificity", "f1"]
    ang = np.linspace(0, 2 * np.pi, len(metrics), endpoint=False).tolist()
    ang += ang[:1]
    for name, c, col in (("A", cA, A_COL), ("B", cB, B_COL)):
        vals = [c[m] for m in metrics] + [c[metrics[0]]]
        ax.plot(ang, vals, color=col, lw=2, label=name)
        ax.fill(ang, vals, color=col, alpha=0.15)
    ax.set_xticks(ang[:-1]); ax.set_xticklabels(metrics, fontsize=10)
    ax.set_ylim(0, 1.1); ax.set_yticks([0, 0.5, 1.0])
    ax.legend(loc="upper right", bbox_to_anchor=(1.3, 1.1))

    # confusion bars
    ax = fig.add_subplot(gs[0, 1])
    cats = ["TP", "FP", "TN", "FN"]
    x = np.arange(4); w = 0.36
    ax.bar(x - w / 2, [cA[c] for c in cats], w, color=A_COL, label="A")
    ax.bar(x + w / 2, [cB[c] for c in cats], w, color=B_COL, label="B")
    for i, c in enumerate(cats):
        ax.text(i - w / 2, cA[c] + 0.15, str(cA[c]), ha="center")
        ax.text(i + w / 2, cB[c] + 0.15, str(cB[c]), ha="center")
    ax.set_xticks(x); ax.set_xticklabels(cats); ax.legend()

    # per-condition table (metabolite names, plain no color)
    ax = fig.add_subplot(gs[1, :])
    ax.axis("off")
    cols = ["substrate", "A", "B", "gold"]
    cell = [[ex_name(mA, c), int(predA[c]), int(predB[c]), int(gold[c])]
            for c in cpds]
    tab = ax.table(cellText=cell, colLabels=cols, loc="center",
                   cellLoc="center", colWidths=[0.32, 0.16, 0.16, 0.16])
    tab.auto_set_font_size(False); tab.set_fontsize(9)

    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(a.out, dpi=200, facecolor="white")
    print("saved", a.out)
    print(json.dumps({"A": cA, "B": cB}, ensure_ascii=False))


if __name__ == "__main__":
    main()
