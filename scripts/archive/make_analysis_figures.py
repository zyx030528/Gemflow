#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Visualize raw downstream analysis results of one gemflow run.

Reads the files written by `gemflow analyze`:
  analysis/substrate_screen.tsv     -> substrate_screen.png
  analysis/auxotrophy_dropone.tsv   -> auxotrophy_dropone.png
  analysis/fva_exchanges.tsv        -> fva_exchanges.png
  analysis/knockout_essential.json  -> knockout_essential.png
  analysis/thermo.json              -> thermo.png

usage:
  python make_analysis_figures.py RUN_DIR [--out OUT_DIR]
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

plt.rcParams.update({'font.size': 9, 'axes.titlesize': 11})

GREEN, RED, GREY, BLUE, AMBER = "#2E7D32", "#C62828", "#607D8B", "#2B5C8A", "#F9A825"


def read_tsv(p: Path) -> list[dict]:
    with p.open(encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f, delimiter="\t")]
    return rows


def _pick(row: dict, *names, default=""):
    low = {k.lower(): k for k in row}
    for n in names:
        if n.lower() in low:
            return row[low[n.lower()]]
    return default


def _num(v, default=0.0):
    try:
        return float(str(v).replace(",", ""))
    except Exception:
        return default


def save(fig, out: Path):
    fig.tight_layout()
    fig.savefig(out, dpi=150, facecolor="white")
    plt.close(fig)
    print("  ->", out)


def fig_substrate(rows, out: Path):
    data = []
    for r in rows:
        name = _pick(r, "name", "substrate", "cpd")
        g = _num(_pick(r, "growth", "growth_rate", "mu"), 0.0)
        feas = str(_pick(r, "feasible", "status", default="")).lower()
        data.append((name, g, feas))
    data.sort(key=lambda x: x[1])
    fig, ax = plt.subplots(figsize=(9, max(4, 0.26 * len(data))))
    colors = [GREEN if g > 0 else GREY for _, g, _ in data]
    ax.barh(range(len(data)), [g for _, g, _ in data], color=colors)
    ax.set_yticks(range(len(data)))
    ax.set_yticklabels([n[:28] for n, _, _ in data], fontsize=7)
    ax.set_xlabel("growth rate (h^-1) with substrate as sole carbon source")
    n_grow = sum(1 for _, g, _ in data if g > 0)
    ax.set_title(f"Substrate screen: {n_grow}/{len(data)} grow")
    ax.spines[["top", "right"]].set_visible(False)
    save(fig, out)


def fig_auxotrophy(rows, out: Path):
    data = []
    for r in rows:
        name = _pick(r, "name", "cpd")
        mu = _num(_pick(r, "mu_without", "growth_without", "mu"), 0.0)
        lvl = str(_pick(r, "level", "status", default="")).lower()
        data.append((name, mu, lvl))
    data.sort(key=lambda x: x[1])
    fig, ax = plt.subplots(figsize=(9, max(4, 0.3 * len(data))))
    colors = [RED if "auxo" in lvl else (AMBER if "partial" in lvl else GREEN)
              for _, _, lvl in data]
    ax.barh(range(len(data)), [m for _, m, _ in data], color=colors)
    ax.set_yticks(range(len(data)))
    ax.set_yticklabels([n[:24] for n, _, _ in data], fontsize=8)
    ax.set_xlabel("growth after dropping the nutrient")
    n_aux = sum(1 for _, _, lvl in data if "auxo" in lvl)
    ax.set_title(f"Drop-one auxotrophy: {n_aux} auxotrophic / {len(data)} tested")
    ax.spines[["top", "right"]].set_visible(False)
    save(fig, out)


def fig_fva(rows, out: Path):
    data = []
    for r in rows:
        rid = _pick(r, "reaction", "rxn", "id", "exchange")
        lo = _num(_pick(r, "min", "minimum", "lb"), 0.0)
        hi = _num(_pick(r, "max", "maximum", "ub"), 0.0)
        data.append((rid, lo, hi))
    data.sort(key=lambda x: x[2] - x[1], reverse=True)
    top = data[:15]
    fig, ax = plt.subplots(figsize=(9, 4.8))
    for i, (rid, lo, hi) in enumerate(reversed(top)):
        ax.plot([lo, hi], [i, i], color=BLUE, lw=2.2)
        ax.plot([lo, lo], [i - 0.3, i + 0.3], color=BLUE, lw=1)
        ax.plot([hi, hi], [i - 0.3, i + 0.3], color=BLUE, lw=1)
    ax.set_yticks(range(len(top)))
    ax.set_yticklabels([r[:30] for r, _, _ in reversed(top)], fontsize=7)
    ax.set_xlabel("flux range (min .. max)")
    ax.axvline(0, color="black", lw=0.6)
    ax.set_title("FVA of exchange reactions (top 15 by range)")
    ax.spines[["top", "right"]].set_visible(False)
    save(fig, out)


def _walk(obj, key):
    """yield every value found under `key` anywhere in the JSON tree"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key:
                yield v
            yield from _walk(v, key)
    elif isinstance(obj, list):
        for it in obj:
            yield from _walk(it, key)


def fig_knockout(data, out: Path):
    ess = None
    for v in _walk(data, "essential"):
        if isinstance(v, list):
            ess = v
            break
    wt = None
    for v in _walk(data, "growth_rate_wt"):
        wt = v
        break
    total = None
    for v in _walk(data, "n_genes_total"):
        total = v
        break
    if not ess:
        print("  (no essential-gene list)")
        return
    fig, axes = plt.subplots(1, 2, figsize=(10, 4))
    ax = axes[0]
    ax.bar(["total", "essential"], [total or len(ess), len(ess)],
           color=[GREY, RED])
    ax.set_title("Knockout screen")
    for i, v in enumerate([total or len(ess), len(ess)]):
        ax.text(i, v + 0.3, str(v), ha="center")
    ax.spines[["top", "right"]].set_visible(False)

    ax = axes[1]
    ratios = []
    for item in ess:
        if isinstance(item, dict):
            g = _num(_pick(item, "growth", "ratio", "mu"), 0.0)
            if wt:
                ratios.append(g / float(wt))
    if ratios:
        ax.hist(ratios, bins=15, color=RED)
        ax.set_xlabel("growth ratio vs wild type (essential genes)")
    else:
        ax.text(0.1, 0.5, "essential genes listed; no growth values",
                fontsize=10)
    ax.set_title(f"{len(ess)} essential genes")
    save(fig, out)


def fig_thermo(data, out: Path):
    entries = []
    for k in ("donor", "acceptor", "threshold"):
        pass
    donors = list(_walk(data, "donor"))
    accs = list(_walk(data, "acceptor"))
    ths = list(_walk(data, "threshold"))
    n = min(len(donors), len(accs), len(ths))
    for i in range(n):
        try:
            entries.append((f"{donors[i]} -> {accs[i]}", float(ths[i])))
        except Exception:
            continue
    if not entries:
        print("  (no thermo thresholds)")
        return
    fig, ax = plt.subplots(figsize=(7, max(2.5, 0.5 * len(entries))))
    labels = [e[0] for e in entries]
    vals = [e[1] for e in entries]
    ax.barh(range(len(vals)), vals, color=AMBER)
    ax.set_yticks(range(len(vals)))
    ax.set_yticklabels(labels, fontsize=9)
    ax.set_xscale("log")
    ax.set_xlabel("equilibrium product activity threshold (log scale)")
    ax.set_title("Thermodynamic thresholds per redox couple")
    ax.spines[["top", "right"]].set_visible(False)
    save(fig, out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    d = Path(a.run_dir).expanduser()
    ad = d / "analysis"
    out = Path(a.out).expanduser() if a.out else d / "figures_analysis"
    out.mkdir(parents=True, exist_ok=True)
    print("run:", d)
    print("out:", out)

    p = ad / "substrate_screen.tsv"
    if p.exists():
        fig_substrate(read_tsv(p), out / "substrate_screen.png")
    p = ad / "auxotrophy_dropone.tsv"
    if p.exists():
        fig_auxotrophy(read_tsv(p), out / "auxotrophy_dropone.png")
    p = ad / "fva_exchanges.tsv"
    if p.exists():
        fig_fva(read_tsv(p), out / "fva_exchanges.png")
    p = ad / "knockout_essential.json"
    if p.exists():
        fig_knockout(json.loads(p.read_text(encoding="utf-8")),
                     out / "knockout_essential.png")
    p = ad / "thermo.json"
    if p.exists():
        fig_thermo(json.loads(p.read_text(encoding="utf-8")),
                   out / "thermo.png")


if __name__ == "__main__":
    main()

