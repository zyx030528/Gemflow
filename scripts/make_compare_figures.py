#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Compare raw (A) vs curated (B) model analysis results, one figure.

Panels (2x2):
  top-left  : substrate_screen  A vs B (bar of growth per carbon source)
  top-right : auxotrophy_dropone A vs B (mu_without, sorted)
  bottom-left: FVA exchange ranges A vs B (top 12 by A range)
  bottom-right: knockout essential count + WT growth A vs B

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

plt.rcParams.update({"font.size": 8, "axes.titlesize": 9})
A_COL, B_COL = "#78909C", "#2B5C8A"
GREEN, RED, GREY = "#2E7D32", "#C62828", "#ECEFF1"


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
    # 与 validate 一致：非 curated 模型需从 genome-medium.csv 载入培养基
    med = Path(a.run_dir) / "genome-medium.csv"
    if med.exists():
        if not Path(a.model_a).name.startswith("model_curated"):
            apply_medium_csv(mA, str(med))
        if not Path(a.model_b).name.startswith("model_curated"):
            apply_medium_csv(mB, str(med))

    # substrate panel: use the gold substrate list (same conditions as validate)
    panel = []
    gpath = Path(a.run_dir) / "gold_substrate.tsv"
    if gpath.exists():
        for ln in gpath.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if ln and not ln.startswith(("#", "condition")):
                c = ln.split()[0]
                panel.append({"cpd": c, "name": c})
    if not panel:
        panel = prof.get("substrates_to_test")
    ssA = substrate_screen(mA, prof, substrates=panel, preserve_medium=True)
    ssB = substrate_screen(mB, prof, substrates=panel, preserve_medium=True)
    names = [r["name"].replace("D-", "").replace("L-", "") for r in ssA]
    gA = [r["growth"] for r in ssA]
    gB = [r["growth"] for r in ssB]

    # auxotrophy
    axA = auxotrophy_dropone(mA, preserve_medium=True)
    axB = auxotrophy_dropone(mB, preserve_medium=True)
    nAuxA = sum(1 for r in axA["rows"] if r.get("auxotroph"))
    nAuxB = sum(1 for r in axB["rows"] if r.get("auxotroph"))
    arowsA = {r["name"]: r["mu_without"] for r in axA["rows"]}
    arowsB = {r["name"]: r["mu_without"] for r in axB["rows"]}
    anames = list(arowsA)

    # fva
    fvA = {r["reaction"]: r for r in fva(mA)}
    fvB = {r["reaction"]: r for r in fva(mB)}
    top = sorted(fvA, key=lambda x: fvA[x]["max"] - fvA[x]["min"], reverse=True)[:12]

    # knockout
    koA = knockout_essential(mA)
    koB = knockout_essential(mB)

    fig, axes = plt.subplots(2, 2, figsize=(13, 9))
    fig.patch.set_facecolor("white")

    # substrate
    ax = axes[0][0]
    idx = np.argsort(gA)
    x = np.arange(len(names))
    ax.barh(x - 0.2, np.array(gA)[idx], 0.4, color=A_COL, label="A")
    ax.barh(x + 0.2, np.array(gB)[idx], 0.4, color=B_COL, label="B")
    ax.set_yticks(x); ax.set_yticklabels([names[i] for i in idx], fontsize=7)
    ax.set_xlabel("growth (1/h)"); ax.legend()
    ax.set_title("Substrate screen: A vs B")

    # auxotrophy
    ax = axes[0][1]
    x = np.arange(len(anames))
    ax.plot(x, [arowsA[n] for n in anames], "o-", color=A_COL, label="A", lw=1.2)
    ax.plot(x, [arowsB[n] for n in anames], "s-", color=B_COL, label="B", lw=1.2)
    ax.set_xticks(x); ax.set_xticklabels(anames, rotation=90, fontsize=7)
    ax.set_ylabel("mu_without"); ax.legend()
    ax.set_title(f"Auxotrophy drop-one (A: {nAuxA}, B: {nAuxB} auxotrophs)")

    # fva ranges
    ax = axes[1][0]
    for i, rid in enumerate(reversed(top)):
        la, ha = fvA[rid]["min"], fvA[rid]["max"]
        lb, hb = fvB[rid]["min"], fvB[rid]["max"]
        ax.plot([la, ha], [i - 0.15, i - 0.15], color=A_COL, lw=2)
        ax.plot([lb, hb], [i + 0.15, i + 0.15], color=B_COL, lw=2)
    ax.set_yticks(range(len(top)))
    ax.set_yticklabels([r for r in reversed(top)], fontsize=6)
    ax.axvline(0, color="black", lw=0.5)
    ax.set_xlabel("flux range"); ax.set_title("FVA (exchanges): top 12")

    # knockout
    ax = axes[1][1]
    ax.bar(["A", "B"], [koA["n_essential"], koB["n_essential"]],
           color=[A_COL, B_COL])
    for i, v in enumerate([koA["n_essential"], koB["n_essential"]]):
        ax.text(i, v + 1, str(v), ha="center", fontsize=10)
    ax.set_title(f"Knockout essential genes "
                 f"(WT growth A={koA['growth_rate_wt']:.3f}, B={koB['growth_rate_wt']:.3f})")
    ax.set_ylabel("n essential")

    fig.tight_layout()
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(a.out, dpi=200, facecolor="white")
    print("saved", a.out)
    print("substrate growA/growB:", sum(1 for v in gA if v > 0), "/",
          sum(1 for v in gB if v > 0))
    print("auxotroph A/B:", nAuxA, "/", nAuxB)
    print("essential A/B:", koA["n_essential"], "/", koB["n_essential"])


if __name__ == "__main__":
    main()
