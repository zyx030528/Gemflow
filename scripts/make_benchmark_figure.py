#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gapseq/CarveMe-style benchmark figure for ONE organism (A vs B layers).

Panels:
  1  metric bars  (accuracy / precision / recall / F1 / MCC)  A vs B
  2  confusion    (TP / FP / TN / FN)                         A vs B
  3  per-condition grid (predicted-A / predicted-B / expected)
  4  analysis summary (substrate growth, knockout essential, memote score)

usage (on server, from ~/gemflow-skill):
  PYTHONPATH=. python scripts/make_benchmark_figure.py RUN_DIR \
      --gold RUN_DIR/gold_substrate.tsv \
      --model-a RUN_DIR/model_A.xml \
      --model-b RUN_DIR/model_curated_02.xml \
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

plt.rcParams.update({"font.size": 10, "axes.titlesize": 12, "axes.spines.top": False,
                     "axes.spines.right": False})
GREEN = "#2E7D32"; RED = "#C62828"; GREY = "#78909C"; BLUE = "#2B5C8A"; AMBER = "#F9A825"
A_COL = "#78909C"; B_COL = "#2B5C8A"


def predict(model, profile, cpds):
    from gemflow.core.analysis import substrate_screen
    subs = [{"cpd": c, "name": c} for c in cpds]
    rows = substrate_screen(model, profile, substrates=subs, preserve_medium=True)
    return {r["substrate"]: r["feasible"] == "grows" for r in rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--gold", required=True)
    ap.add_argument("--model-a", required=True)
    ap.add_argument("--model-b", required=True)
    ap.add_argument("--profile", default="heterotroph_glucose")
    ap.add_argument("--out", default="benchmark.png")
    a = ap.parse_args()

    d = Path(a.run_dir)
    from gemflow.profiles import load_profile
    prof = load_profile(a.profile)

    gold = {}
    for ln in Path(a.gold).read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if not ln or ln.startswith(("#", "condition")):
            continue
        cpd, exp = ln.split()
        gold[cpd] = exp == "1"
    cpds = list(gold)

    mA = cobra.io.read_sbml_model(a.model_a)
    mB = cobra.io.read_sbml_model(a.model_b)
    predA = predict(mA, prof, cpds)
    predB = predict(mB, prof, cpds)

    def conf(pred):
        tp = fp = tn = fn = 0
        for c in cpds:
            e, p = gold[c], pred[c]
            if e and p: tp += 1
            elif e and not p: fn += 1
            elif not e and p: fp += 1
            else: tn += 1
        n = tp + fp + tn + fn
        acc = (tp + tn) / n
        prec = tp / (tp + fp) if tp + fp else None
        rec = tp / (tp + fn) if tp + fn else None
        f1 = 2 * prec * rec / (prec + rec) if prec and rec else None
        mcc = ((tp * tn - fp * fn) / np.sqrt((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn))
               if (tp + fp) * (tp + fn) * (tn + fp) * (tn + fn) else 0.0)
        return dict(TP=tp, FP=fp, TN=tn, FN=fn, accuracy=acc, precision=prec,
                    recall=rec, f1=f1, mcc=mcc)

    cA, cB = conf(predA), conf(predB)

    fig, axes = plt.subplots(2, 2, figsize=(13, 8.5))
    fig.patch.set_facecolor("white")

    # panel 1: metric bars
    ax = axes[0][0]
    names = ["accuracy", "precision", "recall", "f1", "mcc"]
    vA = [(cA[k] or 0) for k in names]
    vB = [(cB[k] or 0) for k in names]
    x = np.arange(len(names))
    w = 0.36
    ax.bar(x - w / 2, vA, w, label="A  gapseq", color=A_COL)
    ax.bar(x + w / 2, vB, w, label="B  +curation", color=B_COL)
    for i in range(len(names)):
        ax.text(i - w / 2, vA[i] + 0.02, f"{vA[i]:.2f}", ha="center", fontsize=8)
        ax.text(i + w / 2, vB[i] + 0.02, f"{vB[i]:.2f}", ha="center", fontsize=8)
    ax.set_xticks(x); ax.set_xticklabels(names)
    ax.set_ylim(-0.2, 1.15); ax.legend(); ax.set_title("Metrics (A vs B)")

    # panel 2: confusion
    ax = axes[0][1]
    cats = ["TP", "FP", "TN", "FN"]
    ax.bar([i - w / 2 for i in range(4)], [cA[c] for c in cats], w, label="A", color=A_COL)
    ax.bar([i + w / 2 for i in range(4)], [cB[c] for c in cats], w, label="B", color=B_COL)
    for i, c in enumerate(cats):
        ax.text(i - w / 2, cA[c] + 0.15, str(cA[c]), ha="center", fontsize=9)
        ax.text(i + w / 2, cB[c] + 0.15, str(cB[c]), ha="center", fontsize=9)
    ax.set_xticks(range(4)); ax.set_xticklabels(cats); ax.legend()
    ax.set_title("Confusion matrix components")

    # panel 3: per-condition grid
    ax = axes[1][0]
    labels = {"A": [predA[c] for c in cpds],
              "B": [predB[c] for c in cpds],
              "gold": [gold[c] for c in cpds]}
    for row, (name, vec) in enumerate(labels.items()):
        for col, v in enumerate(vec):
            ax.add_patch(plt.Rectangle((col, row), 1, 1,
                         facecolor=GREEN if v else "#ECEFF1", edgecolor="white"))
    # highlight fixed FPs (gold False) and FN (gold True, B False)
    for col, c in enumerate(cpds):
        if not gold[c] and predA[c] and not predB[c]:
            ax.plot([col, col + 1], [2, 2], color=RED, lw=3)
    ax.set_xlim(0, len(cpds)); ax.set_ylim(0, 3)
    ax.set_yticks([0.5, 1.5, 2.5]); ax.set_yticklabels(["A", "B", "gold"])
    ax.set_xticks([i + 0.5 for i in range(len(cpds))])
    ax.set_xticklabels([c.replace("cpd", "") for c in cpds], rotation=90, fontsize=7)
    ax.set_title("Per-condition: green = grows")

    # panel 4: analysis summary text
    ax = axes[1][1]
    ax.axis("off")
    lines = ["Analysis summary (C. glutamicum ATCC 13032)", ""]
    ko = d / "analysis" / "knockout_essential.json"
    if ko.exists():
        kd = json.loads(ko.read_text(encoding="utf-8"))
        lines.append(f"genes total / essential : {kd.get('n_genes_total')} / {kd.get('n_essential')}")
        lines.append(f"wild-type growth rate   : {kd.get('growth_rate_wt', 0):.3f} /h")
    mem = d / "analysis" / "memote.json"
    if mem.exists():
        md = json.loads(mem.read_text(encoding="utf-8"))
        s = md.get("score")
        if isinstance(s, (int, float)):
            lines.append(f"MEMOTE score            : {s:.3f}")
    lines += ["", "A -> B delta:", f"  accuracy  {cA['accuracy']:.3f} -> {cB['accuracy']:.3f}",
              f"  F1        {cA['f1'] or 0:.3f} -> {cB['f1'] or 0:.3f}",
              f"  MCC       {cA['mcc']:.3f} -> {cB['mcc']:.3f}"]
    ax.text(0.02, 0.98, "\n".join(lines), va="top", fontsize=10, family="monospace")

    fig.tight_layout()
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(a.out, dpi=200, facecolor="white")
    print("saved", a.out)
    print(json.dumps({"A": cA, "B": cB}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
