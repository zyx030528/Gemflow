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

from gemflow.core import workflow as w
from gemflow.core import apply_medium_csv
from gemflow.core import analysis as A
from gemflow.profiles import load_profile


def _read(path: str) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        lines = [ln for ln in f if ln.strip() and not ln.lstrip().startswith("#")]
    return list(csv.DictReader(lines, delimiter="\t"))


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
                            "predicted": pred.get(cpd),
                            "source": r.get("source", ""),
                            "status": r.get("status", "")})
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
                            "predicted": pred.get(cpd),
                            "source": r.get("source", ""),
                            "status": r.get("status", "")})
        pairs = [(x["expected"], bool(x["predicted"])) for x in details
                 if x["predicted"] is not None]
        result = _confusion(pairs)
    elif kind == "essential":
        ko = A.knockout_essential(model)
        ess = {x["gene"] for x in ko["essential"]}
        for r in rows:
            gene = (r.get("condition") or r.get("gene") or "").strip()
            details.append({"condition": gene, "expected": _as_bool(r["expected"]),
                            "predicted": gene in ess,
                            "source": r.get("source", ""),
                            "status": r.get("status", "")})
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


def review(run_id: str, dataset: str, kind: str, model_path: str = "") -> dict:
    """List mismatches + model reactions + suggested R-rule (no auto apply)."""
    res = validate(run_id, dataset, kind, model_path)
    path = _model_path(run_id, model_path)
    model = cobra.io.read_sbml_model(str(path))
    medium_csv = w._run_dir(run_id) / "genome-medium.csv"
    if not path.name.startswith("model_curated") and medium_csv.exists():
        apply_medium_csv(model, str(medium_csv))

    rows = []
    for d in res.get("details", []):
        if d.get("predicted") is None or bool(d["expected"]) == bool(d["predicted"]):
            continue
        condition = str(d.get("condition", ""))
        expected = bool(d["expected"])
        predicted = bool(d["predicted"])
        direction = "FP" if predicted and not expected else "FN"
        reactions = []
        if kind in ("auxotrophy", "substrate"):
            for rxn in model.reactions:
                if any(met.id.split("_")[0] == condition for met in rxn.metabolites):
                    reactions.append(f"{rxn.id}({rxn.name[:35]})")
                    if len(reactions) >= 8:
                        break
        elif kind == "essential":
            if condition in model.genes:
                reactions = [f"{r.id}({r.name[:35]})" for r in model.genes.get_by_id(condition).reactions][:8]

        if kind == "auxotrophy":
            if predicted and not expected:
                rule = "R7/R2"
                action = "add a biosynthesis reaction (model auxotroph, literature prototroph)"
            else:
                rule = "R3"
                action = "seal a biosynthesis reaction (model prototroph, literature auxotroph)"
        elif kind == "substrate":
            if direction == "FP":
                rule = "R3/R6"
                action = "seal uptake/pathway or demote the table row"
            else:
                rule = "R7/R2"
                action = "add transporter/pathway or retry find"
        else:
            rule = "R3/R7"
            action = "inspect gene-reaction and seal/add with evidence"

        rows.append({
            "condition": condition,
            "expected": int(expected),
            "predicted": int(predicted),
            "direction": direction,
            "model_reactions": "; ".join(reactions),
            "suggested_rule": rule,
            "suggested_action": action,
            "source": d.get("source", ""),
            "status": d.get("status", ""),
        })

    d = w._run_dir(run_id)
    tsv = d / f"review_{kind}.tsv"
    with tsv.open("w", encoding="utf-8", newline="") as f:
        cols = ["condition", "expected", "predicted", "direction",
                "model_reactions", "suggested_rule", "suggested_action",
                "source", "status"]
        import csv as _csv
        wtr = _csv.DictWriter(f, fieldnames=cols, delimiter="\t")
        wtr.writeheader()
        wtr.writerows(rows)

    md = d / f"review_{kind}.md"
    lines = [f"# Review: {kind}", "",
             f"- run: {run_id}", f"- dataset: {res['dataset']}",
             f"- accuracy: {res.get('accuracy')}", f"- n: {res.get('n')}",
             "", "| condition | expected | predicted | direction | rule | reactions |",
             "|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['condition']} | {r['expected']} | {r['predicted']} | "
                     f"{r['direction']} | {r['suggested_rule']} | {r['model_reactions']} |")
    lines += ["", "No automatic apply. Confirm the reaction and evidence first.", ""]
    md.write_text("\n".join(lines), encoding="utf-8")
    return {**res, "mismatches": len(rows), "review_tsv": str(tsv),
            "review_md": str(md), "rows": rows}
