#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 4 — 分析（底物 / 营养缺陷 / 敲除 / FVA / 热力学）。

统一入口：给定模型 + profile，跑全套并导出 TSV。菌种无关 —— 只依赖 profile。
"""
import json
import os

from gemflow.core import load, apply_profile, optimize
from gemflow.core.analysis import (
    fva, knockout_essential, substrate_screen, auxotrophy_dropone,
    pfba_solution, reaction_essentiality, blocked_reactions, shadow_prices,
)
from gemflow.core.thermo import threshold
from gemflow.profiles import load_profile


def analyze(model_path, profile_name, out_dir, thermo_pair=None):
    """跑全套分析，写 TSV/JSON，返回结果摘要。"""
    profile = load_profile(profile_name)
    model = load(model_path)
    model, bio = apply_profile(model, profile)
    model.objective = bio
    sol = optimize(model)
    if sol.status != "optimal":
        return {"error": "no feasible growth", "status": sol.status}

    os.makedirs(out_dir, exist_ok=True)
    summary = {"profile": profile_name, "growth_rate": round(float(sol.objective_value), 6)}

    def dump(name, rows, keys):
        p = os.path.join(out_dir, name + ".tsv")
        with open(p, "w", encoding="utf-8") as f:
            f.write("\t".join(keys) + "\n")
            for r in rows:
                f.write("\t".join(str(r.get(k, "")) for k in keys) + "\n")
        summary[name] = p
        return p

    sub = substrate_screen(model, profile)
    dump("substrate_screen", sub, ["substrate", "name", "growth", "feasible"])

    aux = auxotrophy_dropone(model)
    dump("auxotrophy_dropone", aux["rows"],
         ["cpd", "name", "category", "mu_without", "level", "auxotroph"])
    summary["auxotrophy_mu_base"] = aux["mu_base"]
    summary["auxotrophy_counts"] = {
        cat: sum(1 for r in aux["rows"] if r["category"] == cat)
        for cat in ("amino_acid", "vitamin", "nucleobase", "nucleoside", "cofactor")
    }

    fva_rows = fva(model, "exchanges")
    dump("fva_exchanges", fva_rows, ["reaction", "name", "min", "max"])

    ko = knockout_essential(model)
    with open(os.path.join(out_dir, "knockout_essential.json"), "w", encoding="utf-8") as f:
        json.dump(ko, f, ensure_ascii=False, indent=2)
    summary["n_essential"] = ko["n_essential"]

    rdel = reaction_essentiality(model)
    with open(os.path.join(out_dir, "reaction_essentiality.json"), "w", encoding="utf-8") as f:
        json.dump(rdel, f, ensure_ascii=False, indent=2)
    summary["n_essential_reactions"] = rdel["n_essential"]

    blk = blocked_reactions(model)
    with open(os.path.join(out_dir, "blocked_reactions.json"), "w", encoding="utf-8") as f:
        json.dump(blk, f, ensure_ascii=False, indent=2)
    summary["n_blocked"] = blk["n_blocked"]

    sp = shadow_prices(model, sol)
    dump("shadow_prices", sp, ["metabolite", "name", "shadow_price"])

    pf = pfba_solution(model)
    summary["pfba_growth"] = round(float(pf.fluxes.get("bio1", 0.0)), 6)

    if thermo_pair:
        d, a = thermo_pair
        summary["thermo"] = {"donor": d, "acceptor": a,
                             "threshold": round(float(threshold(d, a)), 6)}
    else:
        t = profile.get("thermo") or {}
        if t.get("donor") and t.get("acceptor"):
            summary["thermo"] = {"donor": t["donor"], "acceptor": t["acceptor"],
                                 "threshold": round(float(threshold(t["donor"], t["acceptor"])), 6)}

    return summary


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="GEM 全套分析")
    ap.add_argument("model_path")
    ap.add_argument("profile")
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args()
    print(json.dumps(analyze(a.model_path, a.profile, a.out_dir), ensure_ascii=False, indent=2))
