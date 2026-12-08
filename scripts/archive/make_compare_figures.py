#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""C. glutamicum A vs B analysis comparison — readable edition.

Four panels:
  top-left  : substrate growth (metabolite NAMES), A vs B, red = corrected FP
  top-right : auxotrophy drop-one (AA names), A vs B
  bottom-left: FVA of the 3 sealed dicarboxylate exchanges (uptake locked in B)
  bottom-right: knockout essential count + WT growth (delta annotated)

usage (server, ~/gemflow-skill):
  PYTHONPATH=. python scripts/make_compare_figures.py RUN_DIR \
      --model-a RUN_DIR/model_A.xml --model-b RUN_DIR/model_curated_02.xml \
      --out RUN_DIR/figures/compare_analysis.png
"""
import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import cobra

plt.rcParams.update({"font.size": 9, "axes.titlesize": 10})
A_COL, B_COL = "#78909C", "#2B5C8A"
RED, GREEN = "#C62828", "#2E7D32"
FIXED = {"cpd00036": "Succinate", "cpd00106": "Fumarate", "cpd00130": "Malate"}


def ex_name(model, cpd):
    """exchange reaction id -> metabolite name"""
    for r in model.reactions:
        if r.id.startswith("EX_") and len(r.metabolites) == 1:
            m = next(iter(r.metabolites))
            if m.id.split("_")[0] == cpd:
                return m.name or cpd
    return cpd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--model-a", required=True)
    ap.add_argument("--model-b", required=True)
    ap.add_argument("--profile", default="heterotroph_glucose")
    ap.add_argument("--out", default="compare_analysis.png")
    a = ap.parse_args()

    from gemflow.core.analysis import (substrate_screen, auxotrophy_dropone,
                                       fva, knockout_essential)
    from gemflow.core.medium import apply_medium_csv
    from gemflow.profiles import load_profile
    prof = load_profile(a.profile)

    mA = cobra.io.read_sbml_model(a.model_a)
    mB = cobra.io.read_sbml_model(a.model_b)
    med = Path(a.run_dir) / "genome-medium.csv"
    if med.exists():
        if not Path(a.model_a).name.startswith("model_curated"):
            apply_medium_csv(mA, str(med))
        if not Path(a.model_b).name.startswith("model_curated"):
            apply_medium_csv(mB, str(med))

    # substrate panel from gold list (+ experimental truth)
    panel = []
    gold = {}
    gpath = Path(a.run_dir) / "gold_substrate.tsv"
    if gpath.exists():
        for ln in gpath.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if ln and not ln.startswith(("#", "condition")):
                parts = ln.split()
                c = parts[0]
                panel.append({"cpd": c, "name": c})
                if len(parts) > 1:
                    gold[c] = parts[1] == "1"
    ssA = substrate_screen(mA, prof, substrates=panel, preserve_medium=True)
    ssB = substrate_screen(mB, prof, substrates=panel, preserve_medium=True)
    labels = [ex_name(mA, r["substrate"]).replace("D-", "").replace("L-", "")
              for r in ssA]
    gA = [r["growth"] for r in ssA]
    gB = [r["growth"] for r in ssB]

    # auxotrophy
    axA = auxotrophy_dropone(mA, preserve_medium=True)
    axB = auxotrophy_dropone(mB, preserve_medium=True)
    anames = [r["name"] for r in axA["rows"]]
    muA = [r["mu_without"] or 0 for r in axA["rows"]]
    muB = [r["mu_without"] or 0 for r in axB["rows"]]

    # fva of the 3 fixed exchanges
    fvA = {r["reaction"]: r for r in fva(mA)}
    fvB = {r["reaction"]: r for r in fva(mB)}
    fex = [f"EX_{c}_e0" for c in FIXED]

    koA = knockout_essential(mA)
    koB = knockout_essential(mB)

    fig, axes = plt.subplots(2, 2, figsize=(12, 8))
    fig.patch.set_facecolor("white")

    # substrate (names + red highlight + experimental truth column)
    ax = axes[0][0]
    idx = np.argsort(gA)
    y = np.arange(len(labels))
    ax.barh(y - 0.2, np.array(gA)[idx], 0.4, color=A_COL, label="A (gapseq)")
    ax.barh(y + 0.2, np.array(gB)[idx], 0.4, color=B_COL, label="B (curated)")
    xmax = max(max(gA), max(gB)) if max(gA + gB) > 0 else 1.0
    for i in range(len(labels)):
        if labels[idx[i]] in FIXED.values():
            ax.text(np.array(gA)[idx[i]] + 0.02, i - 0.2, "A wrong",
                    color=RED, va="center", fontsize=7)
        cpd = ssA[idx[i]]["substrate"]
        if cpd in gold:
            ok = gold[cpd]
            ax.text(xmax * 1.03, i, "✓" if ok else "✗", ha="center",
                    va="center", color=GREEN if ok else RED, fontsize=10,
                    fontweight="bold")
    ax.text(xmax * 1.03, len(labels) - 0.3, "gold", ha="center",
            fontsize=8, color="black")
    ax.set_yticks(y)
    ax.set_yticklabels([labels[i] for i in idx], fontsize=8)
    ax.set_xlabel("growth (1/h)")
    ax.set_xlim(0, xmax * 1.12)
    ax.legend(loc="lower right")
    ax.set_title("Carbon source utilization (✓/✗ = experiment)")

    # auxotrophy (AA names, relative growth = mu_without / mu_base)
    ax = axes[0][1]
    x = np.arange(len(anames))
    baseA = axA.get("mu_base") or 1.0
    baseB = axB.get("mu_base") or 1.0
    relA = [m / baseA for m in muA]
    relB = [m / baseB for m in muB]
    ax.plot(x, relA, "o-", color=A_COL, label="A", lw=1.2)
    ax.plot(x, relB, "s-", color=B_COL, label="B", lw=1.2)
    ax.axhline(0.5, color="gray", ls="--", lw=0.8)
    ax.set_xticks(x)
    ax.set_xticklabels(anames, rotation=90, fontsize=7)
    ax.set_ylim(0, 1.1)
    ax.set_yticks([0, 0.5, 1.0])
    ax.set_ylabel("relative growth after removal\n1 = prototroph, 0 = auxotroph")
    ax.legend(loc="lower right")
    ax.set_title("Amino acid requirement (drop-one)")

    # fva of sealed exchanges
    ax = axes[1][0]
    y = np.arange(len(fex))
    for i, rid in enumerate(fex):
        la, ha = fvA.get(rid, {}).get("min", 0), fvA.get(rid, {}).get("max", 0)
        lb, hb = fvB.get(rid, {}).get("min", 0), fvB.get(rid, {}).get("max", 0)
        ax.plot([la, ha], [i - 0.15, i - 0.15], color=A_COL, lw=3, label="A" if i == 0 else "")
        ax.plot([lb, hb], [i + 0.15, i + 0.15], color=B_COL, lw=3, label="B" if i == 0 else "")
    ax.set_yticks(y)
    ax.set_yticklabels([FIXED[c] for c in FIXED], fontsize=9)
    ax.axvline(0, color="black", lw=0.5)
    ax.set_xlabel("exchange flux range (uptake < 0)")
    ax.legend()
    ax.set_title("FVA of sealed dicarboxylate exchanges")

    # knockout
    ax = axes[1][1]
    bars = ax.bar(["A", "B"], [koA["n_essential"], koB["n_essential"]],
                  color=[A_COL, B_COL], width=0.5)
    dlt = koB["n_essential"] - koA["n_essential"]
    for i, v in enumerate([koA["n_essential"], koB["n_essential"]]):
        ax.text(i, v + 1, str(v), ha="center", fontsize=11)
    ax.text(1.0, koB["n_essential"] / 2, f"{dlt:+d}", ha="center",
            va="center", fontsize=12, color=RED)
    ax.set_title(f"Knockout essential genes  "
                 f"(WT growth A={koA['growth_rate_wt']:.3f}, B={koB['growth_rate_wt']:.3f})")
    ax.set_ylabel("n essential")
    ax.set_ylim(0, max(koA["n_essential"], koB["n_essential"]) * 1.2)

    fig.tight_layout()
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(a.out, dpi=200, facecolor="white")
    print("saved", a.out)


if __name__ == "__main__":
    main()
