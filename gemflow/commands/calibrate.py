#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Growth-rate calibration: rescale biomass so mu_pred == measured mu.

A common normalization used when comparing draft GEMs to measured growth:
the biomass reaction's precursor coefficients are scaled by
mu_pred / mu_target so that the model's predicted growth rate matches the
experiment, without touching reaction directionality or the gene set.

Caveat: this is a unit-normalization heuristic. It preserves the relative
precursor composition but changes the absolute biomass "cost"; for mechanism
use measured biomass composition, GAM/NGAM and uptake rates instead.
"""
from __future__ import annotations

import json
from pathlib import Path

import cobra

from gemflow.core import workflow as w
from gemflow.core import apply_medium_csv


def _pick_biomass(model: cobra.Model) -> cobra.Reaction:
    cands = [r for r in model.reactions if r.id.startswith("bio")]
    if not cands:
        cands = [r for r in model.reactions
                 if "biomass" in r.id.lower() or "bio" in r.id.lower()]
    if not cands:
        raise ValueError("no biomass reaction found")
    return cands[0]


def calibrate(run_id: str, mu_target: float, model_path: str = "",
              medium_csv: str = "") -> dict:
    d = w._run_dir(run_id)
    if model_path:
        path = Path(model_path).expanduser()
    else:
        curated = sorted(d.glob("model_curated_*.xml"))
        path = curated[-1] if curated else d / "model.xml"
    if not path.exists():
        raise ValueError(f"model not found: {path}")
    if mu_target <= 0:
        raise ValueError("mu_target must be > 0")

    m = cobra.io.read_sbml_model(str(path))
    medium = Path(medium_csv).expanduser() if medium_csv else d / "genome-medium.csv"
    if medium.exists():
        apply_medium_csv(m, str(medium))

    bio = _pick_biomass(m)
    sol = m.optimize()
    if sol.status != "optimal":
        raise ValueError(f"base model infeasible on medium: {sol.status}")
    mu_pred = float(sol.fluxes[bio.id])

    # To lower mu, each unit of biomass must consume proportionally more
    # precursors: scale coefficients by mu_pred / mu_target (k > 1 slows it).
    factor = mu_pred / mu_target
    coeffs = dict(bio.metabolites)
    bio.subtract_metabolites(coeffs)
    bio.add_metabolites({met: coef * factor for met, coef in coeffs.items()})

    sol2 = m.optimize()
    mu_new = float(sol2.fluxes[bio.id]) if sol2.status == "optimal" else None

    out_path = d / f"model_calibrated_{mu_target}.xml"
    cobra.io.write_sbml_model(m, str(out_path))

    result = {
        "run_id": run_id,
        "source": str(path),
        "medium": str(medium) if medium.exists() else None,
        "mu_target": mu_target,
        "mu_pred_before": mu_pred,
        "mu_pred_after": mu_new,
        "scaling_factor": factor,
        "biomass_reaction": bio.id,
        "model": str(out_path),
    }
    (d / "calibration.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")
    return result
