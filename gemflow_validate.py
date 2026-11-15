#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Accuracy validation against experimental / literature gold standards.

This is deliberately NOT a self-comparison: the TSV contains expected
phenotypes from experiments or papers. The command computes a confusion matrix
and accuracy/precision/recall/F1/MCC (or MAE/RMSE for growth rates).
"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import cobra

import gemflow_workflow as w
from gemflow.core import apply_medium_csv
from gemflow.core import analysis as A
from gemflow.profiles import load_profile


def _read(path: str) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def _as_bool(value) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "y", "grows", "present")


def _confusion(pairs: list[tuple[bool, bool]]) -> dict:
    tp = sum(1 for e, p in pairs if e and p)
    tn = sum(1 for e, p in pairs if not e and not p)
    fp = sum(1 for e, p in pairs if not e and p)
    fn = sum(1 for e, p in pairs if e and not p)
    n = len(pairs)
    accuracy = (tp + tn) / n if n else None
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = (2 * precision * recall / (precision + recall)
          if precision is not None and recall is not None and precision + recall else None)
    denom = math.sqrt((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn))
    mcc = ((tp * tn - fp * fn) / denom) if denom else 0.0
    return {"n": n, "TP": tp, "FP": fp, "TN": tn, "FN": fn,
            "accuracy": accuracy, "precision": precision,
            "recall": recall, "f1": f1, "mcc": mcc}


def _model_path(run_id: str, override: str = "") -> Path:
    d = w._run_dir(run_id)
    if override:
        p = Path(override).expanduser()
        return p
    curated = sorted(d.glob("model_curated_*.xml"))
    return curated[-1] if curated else d / "model.xml"


def validate(run_id: str, dataset: str, kind: str,
             model_path: str = "") -> dict:
    rows = _read(dataset)
    if not rows:
        raise ValueError(f"empty validation dataset: {dataset}")
    path = _model_path(run_id, model_path)
    model = cobra.io.read_sbml_model(str(path))
    medium_csv = w._run_dir(run_id) / "genome-medium.csv"
    if not path.name.startswith("model_curated") and medium_csv.exists():
        apply_medium_csv(model, str(medium_csv))

    state = w._load_state(run_id)
    profile_name = (state.get("config") or {}).get("profile") or "heterotroph_glucose"
    profile = load_profile(profile_name)

    details = []
    if kind == "auxotrophy":
        res = A.auxotrophy_dropone(model)
        pred = {r.get("cpd"): bool(r.get("auxotroph")) for r in res["rows"]}
        for r in rows:
            cpd = (r.get("condition") or r.get("cpd") or "").strip()
            details.append({"condition": cpd, "expected": _as_bool(r["expected"]),
                            "predicted": pred.get(cpd)})
        pairs = [(x["expected"], bool(x["predicted"])) for x in details
                 if x["predicted"] is not None]
        result = _confusion(pairs)
    elif kind == "substrate":
        cpds = [{"cpd": (r.get("condition") or r.get("cpd") or "").strip(),
                 "name": (r.get("condition") or r.get("cpd") or "").strip()}
                for r in rows]
        screen = A.substrate_screen(model, profile, substrates=cpds, preserve_medium=True)
        pred = {r["substrate"]: r["feasible"] == "grows" for r in screen}
        for r in rows:
            cpd = (r.get("condition") or r.get("cpd") or "").strip()
            details.append({"condition": cpd, "expected": _as_bool(r["expected"]),
                            "predicted": pred.get(cpd)})
        pairs = [(x["expected"], bool(x["predicted"])) for x in details
                 if x["predicted"] is not None]
        result = _confusion(pairs)
    elif kind == "essential":
        ko = A.knockout_essential(model)
        ess = {x["gene"] for x in ko["essential"]}
        for r in rows:
            gene = (r.get("condition") or r.get("gene") or "").strip()
            details.append({"condition": gene, "expected": _as_bool(r["expected"]),
                            "predicted": gene in ess})
        result = _confusion([(x["expected"], x["predicted"]) for x in details])
    elif kind == "growth":
        sol = model.optimize()
        predicted = float(sol.objective_value) if sol.status == "optimal" else 0.0
        errs = []
        for r in rows:
            expected = float(r["expected"])
            errs.append(abs(expected - predicted))
            details.append({"condition": r.get("condition", ""),
                            "expected": expected, "predicted": predicted})
        result = {"n": len(errs),
                  "MAE": sum(errs) / len(errs) if errs else None,
                  "RMSE": math.sqrt(sum(e * e for e in errs) / len(errs)) if errs else None,
                  "model_growth": predicted}
    else:
        raise ValueError(f"unknown validation kind: {kind}")

    out = {"run_id": run_id, "dataset": str(Path(dataset).resolve()),
           "kind": kind, "model": str(path), **result, "details": details}
    report = w._run_dir(run_id) / f"validation_{kind}.json"
    report.write_text(json.dumps(out, ensure_ascii=False, indent=2, default=str),
                      encoding="utf-8")
    out["report"] = str(report)
    return out
