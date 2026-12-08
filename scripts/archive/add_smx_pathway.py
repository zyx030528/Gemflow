#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Add the SMX (sulfamethoxazole) degradation pathway to a gemflow model.

Pathway (Liu et al., ES&T 2026, es6c01020, Table S1.2.1):
  SMX_HYDRO   SMX + O2 + 2 NADH + 2 H+ -> AM5I + SFA + H2O + 2 NAD+
  SFA_DE      SFA -> PAMP + SO2
  PAMP_DE     PAMP + O2 + 3 NADH + 3 H+ -> THB + 3 NAD+
  THB_OX      THB + O2 -> MALAC
  MALAC       MALAC + NADH + H+ -> 3OXOADP + NAD+
  OXOADP_TCA  SUCCoA + 3OXOADP -> OXADPCoA + SUCC
  OXOADP_CLEAVAGE  OXADPCoA + CoA -> ACCoA + SUCCoA

Usage:
  python add_smx_pathway.py --model in.xml --out model_smx.xml [--check-only]
        [--smx-uptake 50] [--close-carbon]

--check-only : only report which metabolites already exist / must be added
--close-carbon: close all carbon exchanges except SMX+CO2 (sole-carbon test)
"""
import argparse
import sys

import cobra

# id -> (name, formula, charge); formula "" = let cobra skip charge check
NEW = {
    "smx":  ("Sulfamethoxazole", "C10H11N3O3S", 0),
    "am5i": ("3-Amino-5-methylisoxazole", "C4H6N2O", 0),
    "sfa":  ("Sulfanilate", "C6H7NO3S", 0),
    "pamp": ("4-Aminophenol", "C6H7NO", 0),
}
# existing ModelSEED compounds we try to reuse
REUSE = {
    "thb":     "cpd01822",   # 1,2,4-benzenetriol
    "malac":   "cpd01498",   # maleylacetate
    "oxoadp":  "cpd00630",   # 3-oxoadipate
    "succ":    "cpd00036",
    "succoa":  "cpd00078",
    "accoa":   "cpd00022",
    "coa":     "cpd00087",
    "so2":     "cpd00081",
    "o2":      "cpd00007",
    "nadh":    "cpd00004",
    "nad":     "cpd00003",
    "h":       "cpd00067",
    "h2o":     "cpd00001",
}


def find_met(model, cpd):
    for m in model.metabolites:
        if m.id.split("_")[0] == cpd:
            return m
    return None


def ensure_met(model, key, cpd=None, formula=None, name=None):
    """Return a cytosolic metabolite id, creating it if absent."""
    cpd = cpd or key
    m = find_met(model, cpd)
    if m is not None:
        return m.id
    mid = f"{key}_c0"
    model.add_metabolites([cobra.Metabolite(
        mid, name=name or key, formula=formula or "", compartment="c0")])
    print(f"  + metabolite {mid} ({name})", file=sys.stderr)
    return mid


def add_rxn(model, rid, name, stoich, lb=0.0, ub=1000.0):
    if rid in model.reactions:
        print(f"  = {rid} exists, skipped", file=sys.stderr)
        return
    r = cobra.Reaction(rid)
    r.name = name
    r.bounds = (lb, ub)
    model.add_reactions([r])
    r.add_metabolites({model.metabolites.get_by_id(k): v
                       for k, v in stoich.items() if v != 0})
    print(f"  + reaction {rid}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", default="model_smx.xml")
    ap.add_argument("--smx-uptake", type=float, default=50.0)
    ap.add_argument("--close-carbon", action="store_true")
    ap.add_argument("--check-only", action="store_true")
    ap.add_argument("--mode", choices=["full","lumped"], default="full",
                    help="full=SI 7-step chain; lumped=paper sadABC: SMX->AM5I+THB")
    a = ap.parse_args()

    model = cobra.io.read_sbml_model(a.model)
    print(f"model: {len(model.reactions)} rxns, {len(model.metabolites)} mets",
          file=sys.stderr)

    print("== reuse check ==", file=sys.stderr)
    ids = {}
    for key, cpd in REUSE.items():
        m = find_met(model, cpd)
        ids[key] = m.id if m is not None else None
        print(f"  {key:8} {cpd} -> {m.id if m else 'MISSING'}", file=sys.stderr)

    print("== new metabolites ==", file=sys.stderr)
    for key, (name, formula, charge) in NEW.items():
        exists = [m.id for m in model.metabolites if m.id.startswith(key)]
        print(f"  {key:8} -> {exists or 'MISSING'}", file=sys.stderr)

    if a.check_only:
        missing = [k for k, v in ids.items() if v is None]
        print(f"MISSING model compounds: {missing}", file=sys.stderr)
        return

    # resolve every partner; create the small molecules if absent
    for key, (name, formula, charge) in NEW.items():
        ids[key] = ensure_met(model, key, formula=formula, name=name)
    for key in ("thb", "malac", "oxoadp", "succ", "succoa", "accoa",
                "coa", "so2", "o2", "nadh", "nad", "h", "h2o"):
        if ids.get(key) is None:
            ids[key] = ensure_met(model, key, name=key)

    # 3-oxoadipyl-CoA 是 CoA 硫酯，先建（无分子式），后面两条反应要用
    if "oxoadpcoa_c0" not in model.metabolites:
        model.add_metabolites([cobra.Metabolite(
            "oxoadpcoa_c0", name="3-Oxoadipyl-CoA", compartment="c0")])

    # 3-oxoadipyl-CoA 是 CoA 硫酯，先建（无分子式），OXOADP_TCA 要用
    if "oxoadpcoa_c0" not in model.metabolites:
        model.add_metabolites([cobra.Metabolite(
            "oxoadpcoa_c0", name="3-Oxoadipyl-CoA", compartment="c0")])

    print("== adding pathway (mode=%s) ==" % a.mode, file=sys.stderr)
    if a.mode == "lumped":
        # 文献正文：sadABC 一步把 SMX 转成 AM5I + THB。
        # sadABC 是单加氧酶复合体 → 必须消耗 O2 + NADH，
        # 否则该反应无能量/还原力代价，任何底物下都能拉满。
        add_rxn(model, "SMX_SADABC",
                "sadABC: SMX + O2 + NADH -> AM5I + THB",
                {ids["smx"]: -1, ids["o2"]: -1, ids["nadh"]: -1,
                 ids["h"]: -1, ids["am5i"]: 1, ids["thb"]: 1,
                 ids["nad"]: 1})
        # THB 只能分泌（终产物）
        thb_e = "thb_e0"
        if thb_e not in model.metabolites:
            model.add_metabolites([cobra.Metabolite(
                thb_e, name="1,2,4-Benzenetriol", formula="C6H6O3",
                compartment="e0")])
        if "EX_thb_e0" not in model.reactions:
            ex = cobra.Reaction("EX_thb_e0")
            ex.bounds = (0.0, 1000.0)
            model.add_reactions([ex])
            ex.add_metabolites({model.metabolites.get_by_id(thb_e): -1})
        if "TRANS_thb" not in model.reactions:
            tr = cobra.Reaction("TRANS_thb")
            tr.bounds = (-1000.0, 1000.0)
            model.add_reactions([tr])
            tr.add_metabolites({model.metabolites.get_by_id(ids["thb"]): -1,
                                model.metabolites.get_by_id(thb_e): 1})
        print("  + EX_thb_e0 / TRANS_thb", file=sys.stderr)
    else:
        add_rxn(model, "SMX_HYDRO",
                "sulfamethoxazole hydrolysis",
                {ids["smx"]: -1, ids["o2"]: -1, ids["nadh"]: -2, ids["h"]: -2,
                 ids["am5i"]: 1, ids["sfa"]: 1, ids["h2o"]: 1, ids["nad"]: 2})
        add_rxn(model, "SFA_DE", "sulfanilate desulfonation",
                {ids["sfa"]: -1, ids["pamp"]: 1, ids["so2"]: 1})
        add_rxn(model, "PAMP_DE", "aminophenol deamination/hydroxylation",
                {ids["pamp"]: -1, ids["o2"]: -1, ids["nadh"]: -3, ids["h"]: -3,
                 ids["thb"]: 1, ids["nad"]: 3})
        add_rxn(model, "THB_OX", "benzenetriol ring cleavage",
            {ids["thb"]: -1, ids["o2"]: -1, ids["malac"]: 1},
            lb=-1000.0)
        add_rxn(model, "MALAC", "maleylacetate -> 3-oxoadipate",
                {ids["malac"]: -1, ids["nadh"]: -1, ids["h"]: -1,
                 ids["oxoadp"]: 1, ids["nad"]: 1}, lb=-1000.0)
        add_rxn(model, "OXOADP_TCA", "3-oxoadipate:succinyl-CoA transferase",
                {ids["succoa"]: -1, ids["oxoadp"]: -1,
                 "oxoadpcoa_c0": 1, ids["succ"]: 1})
        add_rxn(model, "OXOADP_CLEAVAGE", "3-oxoadipyl-CoA thiolase",
            {"oxoadpcoa_c0": -1, ids["coa"]: -1,
             ids["accoa"]: 1, ids["succoa"]: 1})


    # exchange + transport for SMX
    if "EX_smx_e0" not in model.reactions:
        smx_e = cobra.Metabolite("smx_e0", name="Sulfamethoxazole", compartment="e0")
        model.add_metabolites([smx_e])
        ex = cobra.Reaction("EX_smx_e0")
        ex.bounds = (-a.smx_uptake, 1000.0)
        model.add_reactions([ex])
        ex.add_metabolites({smx_e: -1})
        tr = cobra.Reaction("TRANS_smx")
        tr.bounds = (-1000.0, 1000.0)
        model.add_reactions([tr])
        tr.add_metabolites({smx_e: -1, model.metabolites.get_by_id(ids["smx"]): 1})
        print("  + EX_smx_e0 / TRANS_smx", file=sys.stderr)

    # 产物必须有出口，否则 FBA 质量平衡会把上游通量压成 0
    for key, label in (("am5i", "3-Amino-5-methylisoxazole"),
                       ("so2", "Sulfite")):
        mid = ids[key]
        eid = f"{key}_e0"
        if eid not in model.metabolites:
            model.add_metabolites([cobra.Metabolite(
                eid, name=label, compartment="e0")])
        ex_id = f"EX_{key}_e0"
        if ex_id not in model.reactions:
            ex = cobra.Reaction(ex_id)
            ex.bounds = (0.0, 1000.0)      # 只允许分泌
            model.add_reactions([ex])
            ex.add_metabolites({model.metabolites.get_by_id(eid): -1})
        tr_id = f"TRANS_{key}"
        if tr_id not in model.reactions:
            tr = cobra.Reaction(tr_id)
            tr.bounds = (-1000.0, 1000.0)
            model.add_reactions([tr])
            tr.add_metabolites({model.metabolites.get_by_id(mid): -1,
                                model.metabolites.get_by_id(eid): 1})
        print(f"  + {ex_id} / {tr_id}", file=sys.stderr)

    if a.close_carbon:
        keep = {ids["o2"], "cpd00011"}   # O2 + CO2
        for r in model.reactions:
            if not r.id.startswith("EX_") or len(r.metabolites) != 1:
                continue
            met = next(iter(r.metabolites))
            if met.id.split("_")[0] in keep:
                continue
            if "C" in (met.formula or ""):
                r.bounds = (0.0, 1000.0)
        for rid in ("EX_smx_e0",):
            if rid in model.reactions:
                model.reactions.get_by_id(rid).bounds = (-a.smx_uptake, 1000.0)

    sol = model.optimize()
    g = sol.objective_value if sol.status == "optimal" else 0.0
    print(f"growth on SMX = {g:.4f}  status={sol.status}", file=sys.stderr)
    cobra.io.write_sbml_model(model, a.out)
    print("saved ->", a.out, file=sys.stderr)


if __name__ == "__main__":
    main()
