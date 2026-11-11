#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Community MVP: build a shared-lumen community from two or more gemflow runs.

This wraps gemflow/community/community.py (shared lumen, cross-feeding) and
adds run loading, shared-medium handling, simulation, and a JSON report.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import cobra

import gemflow_workflow as w
from gemflow.community.community import (
    LUMEN, add_lumen_medium, build_community, crossfeed, growth, set_objective,
)
from gemflow.community.ratio import ratio_sweep, tradeoff


def _biomass_reaction(model) -> str:
    """gapseq models may use bio1 or EX_cpd11416_c0 as the biomass objective."""
    positive = [r.id for r in model.reactions if r.objective_coefficient > 0]
    if positive:
        return positive[0]
    if "bio1" in model.reactions:
        return "bio1"
    raise ValueError("cannot identify biomass objective reaction")


def _load_member(run_id: str):
    state = w._load_state(run_id)
    d = w._run_dir(run_id)
    model_path = w._local_path(state.get("model_path") or (d / "model.xml"))
    if not model_path.exists():
        raise ValueError(f"model not found for {run_id}: {model_path}")
    model = cobra.io.read_sbml_model(str(model_path))
    if not model_path.name.startswith("model_curated"):
        from gemflow.core import apply_profile
        from gemflow.profiles import load_profile
        profile = (state.get("config") or {}).get("profile") or state.get("profile")
        if profile:
            model, bio = apply_profile(model, load_profile(profile))
            model.objective = bio
    return model, model_path


def _close_species_exchanges(community, keep: set[str] | None = None) -> None:
    keep = keep or set()
    for rxn in community.reactions:
        if rxn.id in keep:
            continue
        if len(rxn.metabolites) != 1:
            continue
        met = next(iter(rxn.metabolites))
        if met.compartment == LUMEN and not rxn.id.startswith("EX_comm_"):
            rxn.bounds = (0.0, 0.0)


def build_from_runs(run_ids: list[str], tags: list[str] | None = None,
                    medium: dict | None = None, objective: str = "sum",
                    community_id: str = "") -> dict:
    """Build a shared-lumen community from existing gemflow runs."""
    if len(run_ids) < 2:
        raise ValueError("community needs at least two run_ids")
    tags = tags or [f"sp{i}" for i in range(len(run_ids))]
    if len(tags) != len(run_ids):
        raise ValueError("tags length must match run_ids")
    models = []
    members = []
    bio_orig = []
    for rid, tag in zip(run_ids, tags):
        model, path = _load_member(rid)
        models.append(model)
        bio_orig.append(_biomass_reaction(model))
        members.append({"run_id": rid, "tag": tag, "model": str(path)})

    medium = medium or {"cpd00027": (-10.0, 0.0), "cpd00007": (-10.0, 0.0),
                        "cpd00028": (-1.0, 0.0)}
    community, info = build_community(models, tags=tags, medium=None, objective=objective)
    bio_ids = [f"{tag}_{bid}" for tag, bid in zip(tags, bio_orig)]
    _close_species_exchanges(community, keep=set(bio_ids))
    add_lumen_medium(community, medium)
    # Environment exchanges must allow secretion as well as uptake; otherwise
    # CO2/acetate etc. cannot leave the shared lumen and FBA becomes infeasible.
    for rxn in community.reactions:
        if rxn.id.startswith("EX_comm_"):
            rxn.upper_bound = 1000.0
    set_objective(community, {bid: 1.0 for bid in bio_ids})
    info["biomass"] = bio_ids

    cid = community_id or ("community_" + time.strftime("%Y%m%d_%H%M%S"))
    out = w.RUNS / cid
    out.mkdir(parents=True, exist_ok=True)
    cobra.io.write_sbml_model(community, str(out / "community_model.xml"))
    payload = {"community_id": cid, "members": members, "medium": medium,
               "tags": tags, "biomass": info.get("biomass"),
               "lumen": LUMEN, "n_reactions": len(community.reactions),
               "n_metabolites": len(community.metabolites)}
    (out / "members.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
    return {"community": community, "info": info, "path": str(out), **payload}


def simulate(run_ids: list[str], tags: list[str] | None = None,
             medium: dict | None = None, community_id: str = "",
             fixed_value: float = 0.05) -> dict:
    """Build + FBA + crossfeed + ratio/tradeoff, write simulation.json."""
    built = build_from_runs(run_ids, tags, medium, community_id=community_id)
    community = built["community"]
    info = built["info"]
    sol = growth(community)
    bios = info.get("biomass") or []
    per_species = {}
    if sol.status == "optimal":
        for tag, bid in zip(built["tags"], bios):
            per_species[tag] = round(float(sol.fluxes.get(bid, 0.0)), 6)
    cf = crossfeed(community, sol) if sol.status == "optimal" else []
    tradeoff_rows = []
    if sol.status == "optimal" and len(bios) == 2:
        tradeoff_rows = tradeoff(community, bios[0], bios[1], n=11)
    ratio_rows = []
    if sol.status == "optimal" and len(bios) == 2:
        ratio_rows = ratio_sweep(community, bios[0], bios[1], fixed_value)

    result = {
        "community_id": built["community_id"],
        "members": built["members"],
        "medium": built["medium"],
        "status": sol.status,
        "total_biomass": round(float(sol.objective_value), 6) if sol.status == "optimal" else None,
        "per_species": per_species,
        "crossfeed": cf,
        "tradeoff": tradeoff_rows,
        "ratio_sweep": ratio_rows,
        "model": str(Path(built["path"]) / "community_model.xml"),
    }
    out = Path(built["path"])
    (out / "simulation.json").write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                         encoding="utf-8")
    lines = [
        f"# Community {built['community_id']}",
        "",
        f"- members: {', '.join(m['run_id'] for m in built['members'])}",
        f"- status: {sol.status}",
        f"- total biomass: {result['total_biomass']}",
        f"- per species: {json.dumps(per_species, ensure_ascii=False)}",
        f"- cross-fed metabolites: {len(cf)}",
    ]
    for c in cf[:10]:
        lines.append(f"  - {c['metabolite']}: export {c['exported_by'][:2]} → import {c['imported_by'][:2]}")
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return result
