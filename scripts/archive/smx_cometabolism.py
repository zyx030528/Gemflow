#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SMX cometabolism analysis: the strain cannot GROW on SMX but can DEGRADE it.

Three scenarios (growth fixed to 0, i.e. non-growing cells):
  A  SMX only            : maximise SMX degradation flux
  B  SMX + acetate       : acetate as energy/co-substrate, maximise SMX flux
  C  acetate only        : baseline (no SMX)

Reports per scenario: SMX uptake, pathway fluxes, product secretion
(AM5I, sulfite), acetate consumption, and ATP/NADH turnover proxies.

Usage:
  python smx_cometabolism.py --model H8-17A_SMX.xml [--out smx_flux.tsv]
"""
import argparse
import sys

import cobra

PATH = ["SMX_HYDRO", "SFA_DE", "PAMP_DE", "THB_OX", "MALAC",
        "OXOADP_TCA", "OXOADP_CLEAVAGE"]


def solve(model, smx_open, acetate_open, growth_off=True):
    m = model.copy()
    bio = [r for r in m.reactions if r.id.startswith("bio")]
    if growth_off:
        for r in bio:
            r.bounds = (0.0, 0.0)
    # close all carbon exchanges, then open what the scenario allows
    for r in m.reactions:
        if not r.id.startswith("EX_") or len(r.metabolites) != 1:
            continue
        met = next(iter(r.metabolites))
        if met.id.split("_")[0] in ("cpd00011",):   # CO2 always open
            continue
        if "C" in (met.formula or ""):
            r.bounds = (0.0, 1000.0)
    if "EX_smx_e0" in m.reactions and smx_open:
        m.reactions.get_by_id("EX_smx_e0").bounds = (-1000.0, 0.0)
    if "EX_cpd00029_e0" in m.reactions and acetate_open:
        m.reactions.get_by_id("EX_cpd00029_e0").bounds = (-10.0, 1000.0)

    # objective: maximise SMX degradation flux (first pathway reaction)
    target = "SMX_HYDRO"
    if target not in m.reactions:
        return None, "SMX_HYDRO missing"
    m.objective = m.reactions.get_by_id(target)
    sol = m.optimize()
    if sol.status != "optimal":
        return None, sol.status

    def f(rid):
        return round(float(sol.fluxes.get(rid, 0.0)), 4) if rid in m.reactions else None

    out = {
        "smx_uptake": -f("EX_smx_e0") if "EX_smx_e0" in m.reactions else 0.0,
        "acetate_uptake": -f("EX_cpd00029_e0"),
        "am5i_secreted": f("EX_am5i_e0"),
        "so2_secreted": f("EX_so2_e0"),
        "co2_secreted": f("EX_cpd00011_e0"),
    }
    for rid in PATH:
        out[rid] = f(rid)
    return out, "ok"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", default="smx_flux.tsv")
    a = ap.parse_args()

    model = cobra.io.read_sbml_model(a.model)
    print(f"model: {len(model.reactions)} rxns", file=sys.stderr)

    scen = [("A_smx_only", True, False),
            ("B_smx_plus_acetate", True, True),
            ("C_acetate_only", False, True)]
    rows = []
    for name, smx, ac in scen:
        res, status = solve(model, smx, ac)
        print(f"{name}: {status}", file=sys.stderr)
        if res:
            res["scenario"] = name
            rows.append(res)

    if rows:
        keys = ["scenario", "smx_uptake", "acetate_uptake", "am5i_secreted",
                "so2_secreted", "co2_secreted"] + PATH
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write("\t".join(keys) + "\n")
            for r in rows:
                fh.write("\t".join(str(r.get(k, "")) for k in keys) + "\n")
        print("saved ->", a.out, file=sys.stderr)
        for r in rows:
            print(f"{r['scenario']}: SMX={r['smx_uptake']} "
                  f"acetate={r['acetate_uptake']} "
                  f"AM5I={r['am5i_secreted']} SO2={r['so2_secreted']}")


if __name__ == "__main__":
    main()
