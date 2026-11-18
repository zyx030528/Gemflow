#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Optional MICOM backend for static community FBA.

MICOM is used as the official-style community solver; gemflow keeps the
native shared-lumen model for dFBA and policy experiments.
"""
from __future__ import annotations

import pandas as pd


def available() -> tuple[bool, str]:
    try:
        import micom  # noqa: F401
        return True, ""
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def _micom():
    from micom import Community
    return Community


def build(model_paths: list[str], tags: list[str] | None = None,
          abundances: list[float] | None = None, medium: dict | None = None):
    ok, err = available()
    if not ok:
        raise RuntimeError(f"micom not installed: {err}")
    tags = tags or [f"sp{i}" for i in range(len(model_paths))]
    if len(tags) != len(model_paths):
        raise ValueError("tags length must match model_paths")
    if abundances is None:
        abundances = [1.0 / len(model_paths)] * len(model_paths)
    df = pd.DataFrame({
        "id": tags,
        "file": model_paths,
        "abundance": abundances,
    })
    com = _micom()(df)
    if medium:
        apply_medium(com, medium)
    return com


def _exchange_for(com, cpd: str):
    for rxn in com.reactions:
        if not rxn.id.startswith("EX_"):
            continue
        if len(rxn.metabolites) != 1:
            continue
        met = next(iter(rxn.metabolites))
        if met.id.split("_")[0] == cpd:
            return rxn
    return None


def apply_medium(com, medium: dict) -> None:
    """Apply gemflow medium {cpd: (lb, ub)} to MICOM's medium mapping."""
    m = {}
    for cpd, bounds in medium.items():
        lb = float(bounds[0]) if isinstance(bounds, (list, tuple)) else float(bounds)
        rxn = _exchange_for(com, str(cpd))
        if rxn is not None and lb < 0:
            m[rxn.id] = abs(lb)
    com.medium = m


def simulate(model_paths: list[str], tags: list[str] | None = None,
             abundances: list[float] | None = None, medium: dict | None = None,
             fraction: float | None = None, fluxes: bool = True) -> dict:
    com = build(model_paths, tags, abundances, medium)
    if fraction is not None:
        sol = com.cooperative_tradeoff(fraction=fraction, fluxes=fluxes)
    else:
        sol = com.optimize(fluxes=fluxes)
    members = sol.members.reset_index()
    id_col = "id" if "id" in members.columns else members.columns[0]
    member_rows = []
    for _, row in members.iterrows():
        if str(row.get(id_col)) == "medium":
            continue
        member_rows.append({
            "id": row.get(id_col),
            "abundance": float(row.get("abundance", 0.0)),
            "growth_rate": float(row.get("growth_rate", 0.0)),
        })
    out = {
        "engine": "micom",
        "status": sol.status,
        "total_growth": float(sol.growth_rate) if getattr(sol, "growth_rate", None) is not None else None,
        "members": member_rows,
        "medium": {k: float(v) for k, v in (com.medium or {}).items()},
    }
    if fluxes:
        ex = []
        for rxn in com.reactions:
            if rxn.id.startswith("EX_") and abs(sol.fluxes.get(rxn.id, 0.0)) > 1e-8:
                ex.append({"reaction": rxn.id, "flux": round(float(sol.fluxes[rxn.id]), 6)})
        out["exchange"] = ex
    return out
