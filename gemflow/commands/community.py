#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Community MVP: build a shared-lumen community from gemflow runs or SBML models.

This wraps gemflow/community/community.py (shared lumen, cross-feeding) and
adds run/model loading, shared-medium handling, simulation, and a JSON report.
"""
from __future__ import annotations

import csv
import json
import time
from pathlib import Path

import cobra
import yaml

from gemflow.core import workflow as w
from gemflow.community.community import (
    LUMEN, add_lumen_medium, build_community, crossfeed, growth, set_objective,
)
from gemflow.community.ratio import ratio_range, ratio_sweep, tradeoff
from gemflow.community.dfba import dfba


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


def _default_medium() -> dict:
    return {"cpd00027": (-10.0, 0.0), "cpd00007": (-10.0, 0.0),
            "cpd00028": (-1.0, 0.0)}


def _medium_from_models(models: list) -> dict:
    """Union of each member's open exchange nutrients.

    Avoids hard-coding glucose/O2/heme for organisms (e.g. SC1:MC3) whose real
    medium is peptides/amino acids/inorganics.
    """
    medium = {}
    for model in models:
        for rxn in model.reactions:
            if len(rxn.metabolites) != 1 or rxn.lower_bound >= 0:
                continue
            met = next(iter(rxn.metabolites))
            cpd = met.id.split("_")[0]
            lb = float(rxn.lower_bound)
            if cpd not in medium or lb < medium[cpd][0]:
                medium[cpd] = (lb, 0.0)
    return medium or _default_medium()


# Common ModelSEED salts/vitamins. This is data, not species logic; override
# with medium.inorganic / medium.organic in a consortium config.
DEFAULT_INORGANIC = {
    "cpd00001", "cpd00971", "cpd00205", "cpd00099", "cpd00009", "cpd00254",
    "cpd00063", "cpd00030", "cpd10515", "cpd10516", "cpd00034", "cpd00058",
    "cpd00149", "cpd00244", "cpd11574", "cpd15574", "cpd03387", "cpd00048",
    "cpd00239", "cpd00013", "cpd00011", "cpd03424", "cpd00104", "cpd00087",
    "cpd00305", "cpd00133", "cpd00220", "cpd00644", "cpd00215",
}


def _medium_from_csv(path: Path, organic_scale: float = 1.0,
                     inorganic: set[str] | None = None,
                     organic: set[str] | None = None) -> dict:
    inorganic = inorganic or set()
    organic = organic or set()
    medium = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            cpd = (row.get("compounds") or row.get("cpd") or "").strip()
            if not cpd:
                continue
            try:
                flux = abs(float(row.get("maxFlux") or row.get("flux") or 0))
            except ValueError:
                continue
            if flux <= 0:
                continue
            is_inorg = cpd in inorganic or (cpd in DEFAULT_INORGANIC and cpd not in organic)
            if not is_inorg:
                flux *= float(organic_scale)
            medium[cpd] = (-flux, 0.0)
    if not medium:
        raise ValueError(f"no usable compounds in medium csv: {path}")
    return medium


def _resolve_medium(cfg: dict | None, models: list) -> dict | None:
    """Resolve config.medium against the loaded member models."""
    if not cfg:
        return None
    mode = (cfg.get("mode") or "auto").lower()
    if mode == "auto":
        return None
    if mode == "explicit":
        raw = cfg.get("explicit") or {}
        out = {}
        for cpd, bounds in raw.items():
            if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
                raise ValueError(f"medium.explicit[{cpd}] must be [lb, ub]")
            out[str(cpd)] = (float(bounds[0]), float(bounds[1]))
        return out
    if mode == "union":
        return _medium_from_models(models)
    if mode == "intersection":
        sets = []
        for model in models:
            cpds = set()
            for rxn in model.reactions:
                if len(rxn.metabolites) == 1 and rxn.lower_bound < 0:
                    cpds.add(next(iter(rxn.metabolites)).id.split("_")[0])
            sets.append(cpds)
        common = set.intersection(*sets) if sets else set()
        if not common:
            return _default_medium()
        out = {}
        for model in models:
            for rxn in model.reactions:
                if len(rxn.metabolites) != 1 or rxn.lower_bound >= 0:
                    continue
                cpd = next(iter(rxn.metabolites)).id.split("_")[0]
                if cpd not in common:
                    continue
                lb = float(rxn.lower_bound)
                if cpd not in out or lb > out[cpd][0]:
                    out[cpd] = (lb, 0.0)
        return out
    if mode == "csv":
        csv_path = cfg.get("csv")
        if not csv_path:
            raise ValueError("medium.mode=csv requires medium.csv")
        p = Path(csv_path).expanduser()
        if not p.is_absolute():
            base = cfg.get("_base")
            p = (Path(base) / p).resolve() if base else p.resolve()
        return _medium_from_csv(
            p, float(cfg.get("organic_scale", 1.0)),
            set(cfg.get("inorganic") or []), set(cfg.get("organic") or []))
    raise NotImplementedError(f"medium.mode={mode!r} not implemented")


def _load_model_paths(model_paths: list[str], tags: list[str] | None):
    if len(model_paths) < 2:
        raise ValueError("community needs at least two model paths")
    tags = tags or [f"sp{i}" for i in range(len(model_paths))]
    models, members = [], []
    for path, tag in zip(model_paths, tags):
        p = Path(path).expanduser()
        if not p.exists():
            raise ValueError(f"model not found: {p}")
        models.append(cobra.io.read_sbml_model(str(p)))
        members.append({"run_id": "", "tag": tag, "model": str(p)})
    return models, members, tags


def _apply_policies(community, tags: list[str], bio_ids: list[str],
                    policies: dict | None) -> dict:
    """Apply consortium-level uptake/external/coupling policies.

    Supported (generic, tag-based):
      seal_uptake: {tag: [organic, cpd00047, ...]}
      seal_external: [cpd11640, cpd00047]
      couplings: {tag: {biomass, product, yield, substrates}}
    """
    policies = policies or {}
    report = {"sealed_uptake": 0, "sealed_external": 0, "coupled": [],
              "crossfeed": policies.get("crossfeed", True)}
    allowed = set(tags)
    bio_by_tag = dict(zip(tags, bio_ids))
    protected = {"cpd11640", "cpd01024", "cpd00067"}  # H2/CH4/H+ are cross-feed carriers

    for tag, targets in (policies.get("seal_uptake") or {}).items():
        if tag not in allowed:
            raise ValueError(f"seal_uptake tag not in members: {tag}")
        target_set = {str(x) for x in targets}
        for rxn in community.reactions:
            if not rxn.id.startswith(tag + "_") or rxn.id in bio_ids:
                continue
            for met, coeff in rxn.metabolites.items():
                if met.compartment != LUMEN:
                    continue
                cpd = met.id.split("_")[0]
                if cpd in protected:
                    continue
                selected = cpd in target_set
                if "organic" in target_set and cpd not in DEFAULT_INORGANIC:
                    selected = True
                if not selected:
                    continue
                # coeff < 0: metabolite is a reactant; positive flux = uptake.
                # coeff > 0: metabolite is a product; negative flux = uptake.
                if coeff < 0:
                    rxn.upper_bound = 0.0
                else:
                    rxn.lower_bound = 0.0
                report["sealed_uptake"] += 1
                break

    for cpd in (policies.get("seal_external") or []):
        rid = f"EX_comm_{cpd}"
        rxn = community.reactions.get_by_id(rid) if rid in community.reactions else None
        if rxn is None:
            rxn = community.reactions.get_by_id(f"EX_{cpd}_e0") if f"EX_{cpd}_e0" in community.reactions else None
        if rxn is not None:
            rxn.bounds = (0.0, 0.0)
            report["sealed_external"] += 1

    def _find_met(tag: str, cpd: str):
        for mid in (f"{tag}_{cpd}_c0", f"{tag}_{cpd}_c", f"{tag}_{cpd}"):
            if mid in community.metabolites:
                return community.metabolites.get_by_id(mid)
        for met in community.metabolites:
            if met.id.startswith(f"{tag}_{cpd}"):
                return met
        return None

    for tag, spec in (policies.get("couplings") or {}).items():
        if tag not in allowed:
            raise ValueError(f"coupling tag not in members: {tag}")
        if tag not in bio_by_tag:
            raise ValueError(f"no biomass reaction for coupling tag: {tag}")
        bio = community.reactions.get_by_id(bio_by_tag[tag])
        product = _find_met(tag, str(spec.get("product") or ""))
        if product is None:
            raise ValueError(f"coupling product not found for {tag}: {spec.get('product')}")
        yield_ = float(spec.get("yield", 1.0))
        additions = {product: yield_}
        for cpd, coeff in (spec.get("substrates") or {}).items():
            met = _find_met(tag, str(cpd))
            if met is None:
                raise ValueError(f"coupling substrate not found for {tag}: {cpd}")
            additions[met] = float(coeff) * yield_
        bio.add_metabolites(additions)
        report["coupled"].append(tag)
    return report


def _open_lumen_product_exchanges(community) -> int:
    """Give the shared lumen an outlet for every secreted metabolite.

    Without this, CH4/CO2/acetate produced by a member accumulate in the lumen
    and mass balance makes growth infeasible. Uptake bounds are untouched;
    only the secretion direction is opened.
    """
    added = 0
    for met in community.metabolites:
        if met.compartment != LUMEN:
            continue
        cpd = met.id.split("_")[0]
        if cpd == "cpd11416":  # biomass marker; keep species biomass exchanges
            continue
        rid = f"EX_comm_{cpd}"
        if rid in community.reactions:
            community.reactions.get_by_id(rid).upper_bound = 1000.0
        else:
            r = cobra.Reaction(rid)
            r.add_metabolites({met: -1.0})
            r.bounds = (0.0, 1000.0)
            community.add_reactions([r])
        added += 1
    return added


def _build_loaded(models: list, members: list[dict], tags: list[str],
                  medium: dict | None, objective: str, community_id: str,
                  policies: dict | None = None) -> dict:
    if len(models) < 2:
        raise ValueError("community needs at least two members")
    if len(tags) != len(models):
        raise ValueError("tags length must match members")
    medium = medium or _medium_from_models(models)
    bio_orig = [_biomass_reaction(m) for m in models]

    community, info = build_community(models, tags=tags, medium=None,
                                      objective=objective)
    bio_ids = [f"{tag}_{bid}" for tag, bid in zip(tags, bio_orig)]
    _close_species_exchanges(community, keep=set(bio_ids))
    add_lumen_medium(community, medium)
    # Allow products (CH4/CO2/acetate...) to leave the shared lumen.
    _open_lumen_product_exchanges(community)
    set_objective(community, {bid: 1.0 for bid in bio_ids})
    info["biomass"] = bio_ids
    policy_report = _apply_policies(community, tags, bio_ids, policies)
    info["policies"] = policy_report

    cid = community_id or ("community_" + time.strftime("%Y%m%d_%H%M%S"))
    out = w.RUNS / cid
    out.mkdir(parents=True, exist_ok=True)
    cobra.io.write_sbml_model(community, str(out / "community_model.xml"))
    payload = {"community_id": cid, "members": members, "medium": medium,
               "tags": tags, "biomass": bio_ids, "lumen": LUMEN,
               "n_reactions": len(community.reactions),
               "n_metabolites": len(community.metabolites),
               "policy_report": info.get("policies")}
    (out / "members.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"community": community, "info": info, "path": str(out), **payload}


def build_from_runs(run_ids: list[str], tags: list[str] | None = None,
                    medium: dict | None = None, objective: str = "sum",
                    community_id: str = "") -> dict:
    """Build a shared-lumen community from existing gemflow runs."""
    if len(run_ids) < 2:
        raise ValueError("community needs at least two run_ids")
    tags = tags or [f"sp{i}" for i in range(len(run_ids))]
    models, members = [], []
    for rid, tag in zip(run_ids, tags):
        model, path = _load_member(rid)
        models.append(model)
        members.append({"run_id": rid, "tag": tag, "model": str(path)})
    return _build_loaded(models, members, tags, medium, objective, community_id)


def build_from_models(model_paths: list[str], tags: list[str] | None = None,
                      medium: dict | None = None, objective: str = "sum",
                      community_id: str = "", policies: dict | None = None) -> dict:
    """Build a community from bare SBML models (no gemflow run required)."""
    models, members, tags = _load_model_paths(model_paths, tags)
    return _build_loaded(models, members, tags, medium, objective,
                         community_id, policies)


def _balance_biomass(community, bio_ids: list[str]) -> None:
    """SteadyCom-style equal specific growth: bio_1 = bio_2 = ... (1/h)."""
    if len(bio_ids) < 2:
        return
    ref = community.reactions.get_by_id(bio_ids[0])
    for bid in bio_ids[1:]:
        var = community.reactions.get_by_id(bid)
        expr = ref.flux_expression - var.flux_expression
        community.add_cons_vars(
            community.problem.Constraint(expr, lb=0.0, ub=0.0))


def _simulate_built(built: dict, fixed_value: float = 0.05,
                    balanced: bool = False) -> dict:
    community = built["community"]
    info = built["info"]
    bios = info.get("biomass") or []
    if balanced:
        _balance_biomass(community, bios)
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
    ratio_bounds = None
    if sol.status == "optimal" and len(bios) == 2:
        ratio_rows = ratio_sweep(community, bios[0], bios[1], fixed_value)
        ratio_bounds = ratio_range(community, bios[0], bios[1])

    out = Path(built["path"])
    exchange_path = out / "exchange_summary.tsv"
    with exchange_path.open("w", encoding="utf-8", newline="") as f:
        wtr = csv.writer(f, delimiter="\t")
        wtr.writerow(["reaction", "flux"])
        for rxn in community.reactions:
            if rxn.id.startswith("EX_") and abs(sol.fluxes.get(rxn.id, 0.0)) > 1e-8:
                wtr.writerow([rxn.id, round(float(sol.fluxes[rxn.id]), 6)])

    crossfeed_path = out / "crossfeed.tsv"
    with crossfeed_path.open("w", encoding="utf-8", newline="") as f:
        wtr = csv.writer(f, delimiter="\t")
        wtr.writerow(["metabolite", "exported_by", "imported_by", "net"])
        for c in cf:
            wtr.writerow([
                c["metabolite"],
                "; ".join(f"{r}:{round(float(v), 6)}" for r, v in c["exported_by"]),
                "; ".join(f"{r}:{round(float(v), 6)}" for r, v in c["imported_by"]),
                round(float(c["net"]), 6),
            ])

    ratio_path = out / "ratio_range.tsv"
    with ratio_path.open("w", encoding="utf-8", newline="") as f:
        wtr = csv.writer(f, delimiter="\t")
        wtr.writerow(["ratio", "status", "total", "feasible"])
        for row in (ratio_bounds or {}).get("rows", []):
            wtr.writerow([row["ratio"], row["status"], row["total"], row["feasible"]])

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
        "ratio_range": ratio_bounds,
        "exchange_summary": str(exchange_path),
        "crossfeed_tsv": str(crossfeed_path),
        "ratio_range_tsv": str(ratio_path),
        "model": str(out / "community_model.xml"),
        "path": built["path"],
    }
    (out / "simulation.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")
    lines = [
        f"# Community {built['community_id']}",
        "",
        f"- members: {', '.join(m.get('run_id') or m.get('tag', '') for m in built['members'])}",
        f"- status: {sol.status}",
        f"- total biomass: {result['total_biomass']}",
        f"- per species: {json.dumps(per_species, ensure_ascii=False)}",
        f"- cross-fed metabolites: {len(cf)}",
    ]
    for c in cf[:10]:
        lines.append(f"  - {c['metabolite']}: export {c['exported_by'][:2]} → import {c['imported_by'][:2]}")
    if ratio_bounds:
        lines.append(f"- feasible ratio range: {ratio_bounds.get('min')}–{ratio_bounds.get('max')}"
                     f" (n={ratio_bounds.get('n_feasible')})")
    lines.append(f"- crossfeed table: {crossfeed_path.name}")
    lines.append(f"- ratio table: {ratio_path.name}")
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return result


def simulate(run_ids: list[str], tags: list[str] | None = None,
             medium: dict | None = None, community_id: str = "",
             fixed_value: float = 0.05) -> dict:
    """Build from runs + FBA + crossfeed + ratio/tradeoff."""
    built = build_from_runs(run_ids, tags, medium, community_id=community_id)
    return _simulate_built(built, fixed_value)


def simulate_models(model_paths: list[str], tags: list[str] | None = None,
                    medium: dict | None = None, community_id: str = "",
                    fixed_value: float = 0.05, engine: str = "native",
                    abundances: list[float] | None = None,
                    fraction: float | None = None) -> dict:
    """Build from bare SBML models + FBA + crossfeed + ratio/tradeoff."""
    if engine == "micom":
        from gemflow.community import micom_backend
        return micom_backend.simulate(model_paths, tags, abundances, medium,
                                      fraction=fraction)
    built = build_from_models(model_paths, tags, medium, community_id=community_id)
    return _simulate_built(built, fixed_value)


def load_community_config(path: str) -> dict:
    """Load a generic consortium YAML/JSON config.

    Minimal schema (policies are validated but applied incrementally):
      community_id: name
      members:
        - tag: bsub
          model: /path/bsub.xml
      medium:
        mode: auto | explicit
        explicit: {cpd00027: [-10, 0]}
      objective: sum
      policies: {...}
    """
    p = Path(path).expanduser().resolve()
    if not p.exists():
        raise ValueError(f"community config not found: {p}")
    with p.open(encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    members = cfg.get("members") or []
    if not isinstance(members, list) or len(members) < 2:
        raise ValueError("config.members must list at least two members")
    out_members = []
    for i, m in enumerate(members):
        if isinstance(m, str):
            model = m
            tag = Path(model).stem
        elif isinstance(m, dict):
            model = m.get("model") or m.get("path")
            tag = m.get("tag") or f"sp{i}"
        else:
            raise ValueError(f"invalid member entry: {m!r}")
        if not model:
            raise ValueError(f"member {i} has no model path")
        mp = Path(model).expanduser()
        if not mp.is_absolute():
            mp = (p.parent / mp).resolve()
        if not mp.exists():
            raise ValueError(f"member model not found: {mp}")
        out_members.append({
            "tag": str(tag),
            "model": str(mp),
            "abundance": float(m.get("abundance", 1.0)) if isinstance(m, dict) else 1.0,
        })

    medium_cfg = cfg.get("medium")
    medium = None
    if medium_cfg:
        if not isinstance(medium_cfg, dict):
            raise ValueError("config.medium must be a mapping")
        medium_cfg = dict(medium_cfg)
        medium_cfg["_base"] = str(p.parent)
        mode = (medium_cfg.get("mode") or "auto").lower()
        if mode == "explicit":
            raw = medium_cfg.get("explicit") or {}
            medium = {}
            for cpd, bounds in raw.items():
                if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
                    raise ValueError(f"medium.explicit[{cpd}] must be [lb, ub]")
                medium[str(cpd)] = (float(bounds[0]), float(bounds[1]))
        elif mode not in ("auto", "union", "intersection", "csv"):
            raise NotImplementedError(f"medium.mode={mode!r} not implemented")
    objective = cfg.get("objective") or "sum"
    if isinstance(objective, dict):
        objective = objective.get("mode") or "sum"

    return {
        "path": str(p),
        "community_id": cfg.get("community_id") or ("community_" + p.stem),
        "members": out_members,
        "tags": [m["tag"] for m in out_members],
        "model_paths": [m["model"] for m in out_members],
        "medium": medium,
        "medium_cfg": medium_cfg,
        "objective": objective,
        "policies": cfg.get("policies") or {},
        "raw": cfg,
    }


def build_config(path: str) -> dict:
    cfg = load_community_config(path)
    models, members, tags = _load_model_paths(cfg["model_paths"], cfg["tags"])
    medium = cfg["medium"] if cfg["medium"] is not None else _resolve_medium(
        cfg.get("medium_cfg"), models)
    return _build_loaded(models, members, tags, medium,
                         cfg["objective"], cfg["community_id"],
                         cfg.get("policies"))


def simulate_config(path: str, fixed_value: float = 0.05,
                    engine: str = "native", fraction: float | None = None) -> dict:
    cfg = load_community_config(path)
    models, members, tags = _load_model_paths(cfg["model_paths"], cfg["tags"])
    medium = cfg["medium"] if cfg["medium"] is not None else _resolve_medium(
        cfg.get("medium_cfg"), models)
    if engine == "micom":
        from gemflow.community import micom_backend
        abundances = [float(m.get("abundance", 1.0)) for m in cfg["members"]]
        result = micom_backend.simulate(
            cfg["model_paths"], cfg["tags"], abundances, medium,
            fraction=fraction)
        result["config"] = cfg["path"]
        result["policies"] = cfg["policies"]
        return result
    built = _build_loaded(models, members, tags, medium,
                          cfg["objective"], cfg["community_id"],
                          cfg.get("policies"))
    result = _simulate_built(built, fixed_value,
                            balanced=(cfg["objective"] == "balanced"))
    result["config"] = cfg["path"]
    result["policies"] = cfg["policies"]
    result["policy_report"] = built["info"].get("policies")
    return result


def dfba_config(path: str, total_time: float = 24.0, dt: float = 1.0,
                substrates: dict | None = None) -> dict:
    """Dynamic FBA for a consortium YAML using the native shared-lumen model.

    MICOM is used for static community FBA; this is the Cobra/dFBA dynamic
    counterpart. substrates maps cpd (or exchange id) -> initial amount.
    """
    cfg = load_community_config(path)
    models, members, tags = _load_model_paths(cfg["model_paths"], cfg["tags"])
    medium = cfg["medium"] if cfg["medium"] is not None else _resolve_medium(
        cfg.get("medium_cfg"), models)
    built = _build_loaded(models, members, tags, medium,
                          cfg["objective"], cfg["community_id"],
                          cfg.get("policies"))
    community = built["community"]
    bios = built["info"]["biomass"]

    def _ex(cpd: str):
        for rid in (f"EX_comm_{cpd}", f"EX_{cpd}_e0", f"EX_{cpd}"):
            if rid in community.reactions:
                return rid
        return None

    if substrates:
        subs = {}
        for key, amount in substrates.items():
            rid = key if key in community.reactions else _ex(str(key))
            if rid:
                subs[rid] = float(amount)
    else:
        subs = {}
        for cpd, bounds in (medium or {}).items():
            lb = float(bounds[0]) if isinstance(bounds, (list, tuple)) else float(bounds)
            rid = _ex(str(cpd))
            if rid and lb < 0:
                subs[rid] = abs(lb)

    series = dfba(community, bios, subs, float(total_time), float(dt))
    out = {
        "community_id": built["community_id"],
        "engine": "cobra-dfba",
        "config": cfg["path"],
        "biomass": bios,
        "substrates": subs,
        "total_time": total_time,
        "dt": dt,
        "series": series,
        "path": built["path"],
    }
    (Path(built["path"]) / "dfba.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")
    return out
