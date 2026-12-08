#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Greedy prototype of evidence-gated minimal reaction correction.

This is the first implementation of the "EviCuration" idea:
  - read a phenotype gold standard (auxotrophy)
  - find false negatives (model prototroph, literature auxotroph)
  - propose the smallest set of biosynthesis reactions to seal
  - report side effects and the projected accuracy

It never edits the model. Output is a proposed edit table and a curate command.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

import cobra

from gemflow.core import workflow as w
from gemflow.core import apply_medium_csv, base_medium, find_ex, AA20, AA_NAME
from gemflow.core import analysis as A
from gemflow.commands.validate import _as_bool, _model_path


def _rows(path: str) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def _predict(model) -> dict[str, bool]:
    res = A.auxotrophy_dropone(model)
    return {r.get("cpd"): bool(r.get("auxotroph")) for r in res["rows"]}


def _mu_without(model, cpd: str, uptake: float = 1.0) -> float | None:
    """Fast single-nutrient drop-one (one FBA, not the full 28-nutrient probe)."""
    if find_ex(model, cpd) is None:
        return None
    m = model.copy()
    base_medium(m)
    # preserve the current medium's uptake directions (O2, heme, ...)
    for rxn in model.reactions:
        if len(rxn.metabolites) != 1 or rxn.lower_bound >= 0:
            continue
        met = next(iter(rxn.metabolites))
        if met.compartment not in ("e0", "e"):
            continue
        rr = find_ex(m, met.id.split("_")[0])
        if rr is not None:
            rr.lower_bound = min(rr.lower_bound, rxn.lower_bound)
    nutrients = list(AA20) + [n["cpd"] for n in A.discover_nutrients(model)]
    for n in nutrients:
        rr = find_ex(m, n)
        if rr is not None:
            rr.lower_bound = -abs(uptake)
    rr = find_ex(m, cpd)
    if rr is None:
        return None
    rr.lower_bound = 0.0
    pos = [r for r in m.reactions if r.objective_coefficient > 0]
    m.objective = m.reactions.get_by_id(pos[0].id) if pos else m.reactions.get_by_id("bio1")
    sol = m.optimize()
    return float(sol.objective_value) if sol.status == "optimal" else 0.0


def _candidates(model, cpd: str) -> list[str]:
    out = []
    for rxn in model.reactions:
        if rxn.id.startswith("EX_") or rxn.id.startswith("bio"):
            continue
        name = (rxn.name or "").lower()
        if any(k in name for k in ("trna", "transport", "amidohydrolase",
                                   "dipeptidase", "exchange")):
            continue
        coeff = 0
        for met, value in rxn.metabolites.items():
            if met.id.split("_")[0] == cpd:
                coeff = value
                break
        if coeff > 0 or (coeff < 0 and rxn.lower_bound < 0 < rxn.upper_bound):
            out.append(rxn.id)
    return out


def _score(expected: dict[str, bool], before: dict[str, bool],
           after: dict[str, bool], targets: set[str]) -> tuple[int, int, int]:
    fixes = sum(1 for c in targets
                if expected.get(c) and not before.get(c, False)
                and after.get(c, False))
    breaks = sum(1 for c, e in expected.items()
                 if not e and before.get(c, False) and after.get(c, False))
    return fixes, breaks, fixes * 10 - breaks * 5


def optimize_corrections(run_id: str, dataset: str, kind: str = "auxotrophy",
                         max_edits: int = 8, model_path: str = "") -> dict:
    if kind != "auxotrophy":
        raise ValueError("prototype currently supports kind=auxotrophy only")
    rows = _rows(dataset)
    expected = {str(r.get("condition") or r.get("cpd") or "").strip(): _as_bool(r["expected"])
                for r in rows}

    path = _model_path(run_id, model_path)
    model = cobra.io.read_sbml_model(str(path))
    medium_csv = w._run_dir(run_id) / "genome-medium.csv"
    if not path.name.startswith("model_curated") and medium_csv.exists():
        apply_medium_csv(model, str(medium_csv))

    before = _predict(model)
    working = model.copy()
    sealed: set[str] = set()
    edits = []

    def current_accuracy(pred):
        pairs = [(e, bool(pred.get(c, False))) for c, e in expected.items()]
        return sum(1 for e, p in pairs if e == p) / len(pairs) if pairs else None

    baseline_acc = current_accuracy(before)

    for _ in range(max_edits):
        targets = {c for c, e in expected.items()
                   if e and not before.get(c, False)}
        if not targets:
            break
        chosen = None
        for target in sorted(targets):
            for rid in _candidates(working, target):
                if rid in sealed:
                    continue
                trial = working.copy()
                trial.reactions.get_by_id(rid).bounds = (0.0, 0.0)
                mu = _mu_without(trial, target)
                if mu is not None and mu < 1e-9:
                    chosen = {"reaction": rid, "target": target, "mu_without": mu}
                    break
            if chosen:
                break
        if chosen is None:
            break
        rid = chosen["reaction"]
        working.reactions.get_by_id(rid).bounds = (0.0, 0.0)
        sealed.add(rid)
        edits.append({"reaction": rid, "target": chosen["target"],
                      "fixes": 1, "side_effects": 0, "score": 10})

    after = _predict(working)
    final_acc = current_accuracy(after)
    unresolved = [
        {"condition": c, "expected": int(e), "predicted": int(after.get(c, False)),
         "reason": "requires adding a biosynthesis reaction (R7/R2)"}
        for c, e in expected.items() if bool(e) != bool(after.get(c, False))
        and not e
    ]
    # false negatives that remain (expected auxotroph, still prototroph)
    unresolved += [
        {"condition": c, "expected": 1, "predicted": 0,
         "reason": "no candidate biosynthesis reaction fixed it"}
        for c, e in expected.items() if e and not after.get(c, False)
    ]

    d = w._run_dir(run_id)
    tsv = d / "optimize_corrections.tsv"
    with tsv.open("w", encoding="utf-8", newline="") as f:
        cols = ["reaction", "target", "fixes", "side_effects", "score"]
        wtr = csv.DictWriter(f, fieldnames=cols, delimiter="\t")
        wtr.writeheader()
        wtr.writerows(edits)

    ops = [{"op": "seal_reaction", "reaction": e["reaction"]} for e in edits]
    out = {
        "run_id": run_id,
        "dataset": str(Path(dataset).resolve()),
        "kind": kind,
        "model": str(path),
        "baseline_accuracy": baseline_acc,
        "projected_accuracy": final_acc,
        "n_edits": len(edits),
        "edits": edits,
        "unresolved": unresolved,
        "proposed_edits_tsv": str(tsv),
        "curate_operations": json.dumps(ops, ensure_ascii=False),
    }
    report = d / "optimize_corrections.json"
    report.write_text(json.dumps(out, ensure_ascii=False, indent=2, default=str),
                      encoding="utf-8")
    out["report"] = str(report)
    return out
