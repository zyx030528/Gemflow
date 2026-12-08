#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Co-metabolism screen: for each growth-supporting carbon source, can the
model ALSO degrade SMX while growing?

For each substrate S:
  step1  maximise biomass with S + SMX available   -> growth_max, smx_during
  step2  fix growth at growth_max, maximise SMX_HYDRO -> smx_cometabolic
  also report AM5I / SO2 secretion and whether S uptake changes

Interpretation
  smx_cometabolic > 0  -> SMX can be co-metabolised on that carbon source
  smx_cometabolic = 0  -> degradation blocked / not beneficial on that source

Usage:
  python smx_cometabolism_screen.py --model H8-17A_SMX.xml \
      --substrates "cpd00029,cpd00027,cpd00036,cpd00023" --out smx_comed.tsv
"""
import argparse
import sys

import cobra


def close_carbon(m, model):
    """Exactly replicate gemflow's substrate_screen(preserve_medium=True):
    base_medium(m), then restore O2 (cpd00007) and heme (cpd00028) uptake
    from the original model.  Do NOT hand-roll 'close all C' rules.
    """
    from gemflow.core.medium import base_medium, find_ex
    base_medium(m)
    for cpd in ("cpd00007", "cpd00028"):
        orig = find_ex(model, cpd)
        rr = find_ex(m, cpd)
        if orig is not None and rr is not None and orig.lower_bound < 0:
            rr.bounds = (-10.0, 0.0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--substrates", required=True,
                    help="comma-separated cpd ids")
    ap.add_argument("--out", default="smx_comed.tsv")
    ap.add_argument("--uptake", type=float, default=10.0)
    ap.add_argument("--smx-uptake", type=float, default=50.0)
    a = ap.parse_args()

    base_model = cobra.io.read_sbml_model(a.model)
    bio = [r for r in base_model.reactions if r.id.startswith("bio")]
    if not bio:
        raise SystemExit("no biomass reaction (bio*) in model")
    bio_id = bio[0].id
    if "EX_smx_e0" not in base_model.reactions:
        raise SystemExit("EX_smx_e0 missing: run add_smx_pathway.py first")
    smx_rxn = next((r for r in ("SMX_HYDRO", "SMX_SADABC")
                    if r in base_model.reactions), None)
    if smx_rxn is None:
        raise SystemExit("SMX_HYDRO / SMX_SADABC missing: "
                         "run add_smx_pathway.py first")

    rows = []
    for sub in [x.strip() for x in a.substrates.split(",") if x.strip()]:
        m = base_model.copy()
        close_carbon(m, base_model)
        ex = None
        for r in m.reactions:
            if r.id.startswith("EX_") and len(r.metabolites) == 1:
                met = next(iter(r.metabolites))
                if met.id.split("_")[0] == sub:
                    ex = r
                    break
        if ex is None:
            rows.append((sub, None, 0.0, 0.0, 0.0, 0.0, "no_exchange"))
            continue
        ex.bounds = (-a.uptake, 1000.0)
        m.reactions.get_by_id("EX_smx_e0").bounds = (-a.smx_uptake, 0.0)

        # step1: max growth
        m.objective = m.reactions.get_by_id(bio_id)
        sol1 = m.optimize()
        if sol1.status != "optimal" or sol1.objective_value <= 1e-9:
            rows.append((sub, None, 0.0, 0.0, 0.0, 0.0, "no_growth"))
            continue
        g = float(sol1.objective_value)
        smx_during = -float(sol1.fluxes.get("EX_smx_e0", 0.0))

        # step2: fix growth, maximise SMX degradation
        b = m.reactions.get_by_id(bio_id)
        b.bounds = (g * 0.999, g * 1.001)
        m.objective = m.reactions.get_by_id(smx_rxn)
        sol2 = m.optimize()
        smx_comed = (float(sol2.objective_value)
                     if sol2.status == "optimal" else 0.0)
        am5i = (float(sol2.fluxes.get("EX_am5i_e0", 0.0))
                if sol2.status == "optimal" else 0.0)
        so2 = (float(sol2.fluxes.get("EX_so2_e0", 0.0))
               if sol2.status == "optimal" else 0.0)
        verdict = "yes" if smx_comed > 1e-6 else "no"
        rows.append((sub, round(g, 4), round(smx_during, 4),
                     round(smx_comed, 4), round(am5i, 4), round(so2, 4),
                     verdict))

    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write("substrate\tgrowth\tsmx_at_max_growth\t"
                 "smx_cometabolic\tam5i_secreted\tso2_secreted\tverdict\n")
        for r in rows:
            fh.write("\t".join("" if x is None else str(x) for x in r) + "\n")
    print("saved ->", a.out, file=sys.stderr)
    print(f"{'substrate':<12}{'growth':>8}{'smx@g':>10}{'smx_comed':>11}  verdict")
    for r in rows:
        print(f"{str(r[0]):<12}{str(r[1]):>8}{str(r[2]):>10}{str(r[3]):>11}  {r[6]}")


if __name__ == "__main__":
    main()
