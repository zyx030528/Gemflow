#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Run a substrate-utilization screen on any SBML model (no gemflow run needed).

Each substrate is supplied as the sole carbon/energy source (other carbon
exchanges closed), then FBA reports the growth rate.

Usage:
  python substrate_screen_model.py --model H8-17A.xml \
      --substrates "Acetate,Sulfanilate,Catechol,Protocatechuate,Glucose" \
      --out screen.tsv

Substrate may be a ModelSEED cpd id (cpd00029) or a name (matched
case-insensitively against metabolite names, preferring the _e0 species).
"""
import argparse
import csv
import sys

import cobra


def find_ex(model, cpd):
    want = cpd.split("_")[0]
    for r in model.reactions:
        if not r.id.startswith("EX_"):
            continue
        if len(r.metabolites) != 1:
            continue
        m = next(iter(r.metabolites))
        if m.id.split("_")[0] == want:
            return r
    return None


def met_by_name(model, name):
    key = name.strip().lower()
    best = None
    for m in model.metabolites:
        mn = (m.name or "").strip().lower()
        if not mn:
            continue
        if mn == key and m.id.endswith("_e0"):
            return m
        if key in mn and m.id.endswith("_e0") and best is None:
            best = m
    if best is not None:
        return best
    for m in model.metabolites:
        mn = (m.name or "").strip().lower()
        if key in mn:
            return m
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--substrates", required=True,
                    help="comma-separated cpd ids or names")
    ap.add_argument("--out", default="substrate_screen.tsv")
    ap.add_argument("--uptake", type=float, default=10.0)
    a = ap.parse_args()

    model = cobra.io.read_sbml_model(a.model)
    base = model.slim_optimize() or 0.0
    print(f"model: {len(model.reactions)} rxns, {len(model.metabolites)} mets, "
          f"base growth={base:.4f}", file=sys.stderr)

    rows = []
    for item in [x.strip() for x in a.substrates.split(",") if x.strip()]:
        m = model.copy()
        # 只关"含碳"的交换（真碳源），矿物/维生素/O2/CO2/水 全部保留。
        # CO2 视为无机碳，永远保留（回补反应需要）。
        always = {"cpd00011"}          # CO2
        for r in m.reactions:
            if not r.id.startswith("EX_") or len(r.metabolites) != 1:
                continue
            met = next(iter(r.metabolites))
            base_id = met.id.split("_")[0]
            if base_id in always:
                continue
            formula = (met.formula or "")
            if "C" not in formula:      # 无机盐/水/O2/H+ 等，保留
                continue
            r.bounds = (0.0, 1000.0)    # 含碳 → 本次不作为碳源
        ex = None
        if item.lower().startswith("cpd"):
            ex = find_ex(m, item)
        else:
            met = met_by_name(m, item)
            if met is not None:
                ex = find_ex(m, met.id.split("_")[0])
        if ex is None:
            rows.append((item, "-", 0.0, "no_exchange"))
            continue
        ex.bounds = (-a.uptake, 1000.0)
        sol = m.optimize()
        g = sol.objective_value if sol.status == "optimal" else 0.0
        rows.append((item, ex.id, round(float(g), 6),
                     "grows" if g > 1e-6 else "no_growth"))

    with open(a.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["substrate", "exchange", "growth", "verdict"])
        w.writerows(rows)
    for r in rows:
        print("{:<24} {:>10}  {}".format(r[0], r[2], r[3]))
    print("saved ->", a.out, file=sys.stderr)


if __name__ == "__main__":
    main()
