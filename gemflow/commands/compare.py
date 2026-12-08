#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Compare a gemflow model with a manually curated model under one medium."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import cobra

from gemflow.core import workflow as w
from gemflow.core import apply_medium_csv
from gemflow.core import analysis as A


def _model(run_id: str, override: str = "") -> Path:
    d = w._run_dir(run_id)
    if override:
        return Path(override).expanduser()
    curated = sorted(d.glob("model_curated_*.xml"))
    return curated[-1] if curated else d / "model.xml"


def _summary(model_path: Path, medium: Path | None) -> dict:
    m = cobra.io.read_sbml_model(str(model_path))
    if medium and medium.exists():
        apply_medium_csv(m, str(medium))
    sol = m.optimize()
    aux = A.auxotrophy_dropone(m)
    return {
        "model": str(model_path),
        "reactions": len(m.reactions),
        "metabolites": len(m.metabolites),
        "genes": len(m.genes),
        "objective": str(m.objective.expression),
        "growth_status": sol.status,
        "growth": round(float(sol.objective_value), 6) if sol.status == "optimal" else None,
        "mu_base": aux.get("mu_base"),
        "n_auxotrophic": sum(1 for r in aux.get("rows", [])
                             if r.get("auxotroph") is True),
        "reaction_ids": {r.id for r in m.reactions},
        "gene_ids": {g.id for g in m.genes},
        "exchange_flux": {
            r.id: round(float(r.flux), 6)
            for r in m.reactions
            if r.id.startswith("EX_") and abs(r.flux) > 1e-6
        },
    }


def compare_models(run_id: str, manual_model: str, medium_csv: str = "",
                   model_path: str = "") -> dict:
    auto_path = _model(run_id, model_path)
    manual_path = Path(manual_model).expanduser()
    if not auto_path.exists():
        raise ValueError(f"auto model not found: {auto_path}")
    if not manual_path.exists():
        raise ValueError(f"manual model not found: {manual_path}")

    medium = Path(medium_csv).expanduser() if medium_csv else w._run_dir(run_id) / "genome-medium.csv"
    if not medium.exists():
        medium = None

    a = _summary(auto_path, medium)
    b = _summary(manual_path, medium)
    common_rxn = a["reaction_ids"] & b["reaction_ids"]
    common_gene = a["gene_ids"] & b["gene_ids"]
    exchange_diff = []
    for rid in sorted(set(a["exchange_flux"]) | set(b["exchange_flux"])):
        av = a["exchange_flux"].get(rid)
        bv = b["exchange_flux"].get(rid)
        if av != bv:
            exchange_diff.append({"reaction": rid, "gemflow": av, "manual": bv})

    # Do not serialize the giant ID sets in the JSON.
    for x in (a, b):
        x.pop("reaction_ids", None)
        x.pop("gene_ids", None)

    out = {
        "run_id": run_id,
        "medium": str(medium) if medium else None,
        "gemflow": a,
        "manual": b,
        "reaction_overlap": len(common_rxn),
        "gene_overlap": len(common_gene),
        "exchange_differences": exchange_diff,
    }
    d = w._run_dir(run_id)
    (d / "compare_manual.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    tsv = d / "compare_manual.tsv"
    rows = [
        ("model", b["model"], a["model"]),
        ("reactions", b["reactions"], a["reactions"]),
        ("metabolites", b["metabolites"], a["metabolites"]),
        ("genes", b["genes"], a["genes"]),
        ("growth", b["growth"], a["growth"]),
        ("mu_base", b["mu_base"], a["mu_base"]),
        ("n_auxotrophic", b["n_auxotrophic"], a["n_auxotrophic"]),
        ("reaction_overlap", len(common_rxn), len(common_rxn)),
        ("gene_overlap", len(common_gene), len(common_gene)),
    ]
    with tsv.open("w", encoding="utf-8", newline="") as f:
        wtr = csv.writer(f, delimiter="\t")
        wtr.writerow(["metric", "manual", "gemflow"])
        wtr.writerows(rows)

    out["report_json"] = str(d / "compare_manual.json")
    out["report_tsv"] = str(tsv)
    return out
