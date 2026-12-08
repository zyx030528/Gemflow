#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow ablation: A/B/C three-layer comparison.

A  gapseq raw model (model.xml)          vs gold
B  + deterministic curation (curated)    vs gold
C  + LLM verified facts coverage: how many gold conditions the verified
   facts explain beyond the deterministic layer, and which are still wrong
   (fix targets for R2/R3/R7). Facts never edit the model by themselves;
   the actual edit goes through `gemflow review` + `gemflow curate`.
"""
from __future__ import annotations

import json
from pathlib import Path

from gemflow.core import workflow as w

_METRICS = ("accuracy", "f1", "mcc", "TP", "FP", "TN", "FN")


def _pick(v: dict, keys) -> dict:
    return {k: v.get(k) for k in keys if k in v}


def make_gold(run_id: str, kind: str, rows: str, source: str,
              out: str = "") -> dict:
    """Write a provenance-carrying gold TSV from manually curated data.

    rows: "cpd00035:0,cpd00041:0" (condition:expected pairs).
    source: e.g. "EcoCyc auxotrophy table (PMID:...)" — experimental data
    only; never LLM output.
    """
    pairs = []
    for chunk in (rows or "").split(","):
        if not chunk.strip():
            continue
        cond, exp = chunk.rsplit(":", 1)
        pairs.append((cond.strip(), exp.strip()))
    if not pairs:
        raise ValueError("--rows must be condition:expected pairs")
    d = w._run_dir(run_id)
    path = Path(out).expanduser() if out else d / f"gold_{kind}.tsv"
    lines = [f"# gold dataset: {kind}",
             f"# source: {source}",
             "condition\texpected"]
    for cond, exp in pairs:
        lines.append(f"{cond}\t{exp}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"run_id": run_id, "kind": kind, "source": source,
            "n": len(pairs), "dataset": str(path),
            "next_step": f"gemflow ablation {run_id} --kind {kind} "
                         f"--dataset {path}"}


def ablation(run_id: str, kind: str, gold: str, baseline_model: str = "",
             curated_model: str = "", curated_c: str = "") -> dict:
    from gemflow.commands.validate import validate
    d = w._run_dir(run_id)
    gold = Path(gold).expanduser()
    if not gold.exists():
        raise FileNotFoundError(f"gold dataset not found: {gold}")

    base = Path(baseline_model).expanduser() if baseline_model else d / "model.xml"
    if not base.exists():
        raise FileNotFoundError(f"baseline model not found: {base}")

    curated = (Path(curated_model).expanduser() if curated_model
               else (sorted(d.glob("model_curated_*.xml"))[-1]
                     if list(d.glob("model_curated_*.xml")) else base))

    a = validate(run_id, str(gold), kind, model_path=str(base))
    b = validate(run_id, str(gold), kind, model_path=str(curated))

    rows = [
        {"layer": "A_gapseq", "model": str(base), **_pick(a, _METRICS)},
        {"layer": "B_deterministic", "model": str(curated),
         **_pick(b, _METRICS)},
    ]

    facts_path = d / "facts_applied.json"
    facts = {}
    if facts_path.exists():
        rec = json.loads(facts_path.read_text(encoding="utf-8"))
        for f in rec.get("applied") or []:
            cpd = f.get("cpd") or (f.get("condition")
                                   if f.get("dataset_kind") == "auxotrophy"
                                   else None)
            if cpd:
                facts[cpd] = f.get("expected")

    details = b.get("details") or []
    covered, already, fix_targets = 0, 0, []
    for cpd, expected in facts.items():
        det = next((x for x in details if x.get("condition") == cpd), None)
        if det is None:
            continue
        covered += 1
        if det.get("predicted") == bool(expected):
            already += 1
        else:
            if expected:
                rule = "R2/R7 add biosynthesis"
                cmd = (f"gemflow review {run_id} --kind {kind} "
                       f"--dataset {gold}  # then add the missing pathway "
                       f"with evidence")
            else:
                rule = "R3 seal product"
                cmd = (f'gemflow curate {run_id} --operations '
                       f'\'[{{"op":"seal_exchange","cpd":"{cpd}"}}]\' '
                       f'--evidence "verified literature fact"')
            fix_targets.append({"condition": cpd, "expected": expected,
                                "predicted": det.get("predicted"),
                                "suggested_rule": rule,
                                "cli_command": cmd})

    c_row = {
        "layer": "C_LLM_facts",
        "model": str(curated),
        "facts_applied": len(facts),
        "gold_conditions_covered_by_facts": covered,
        "already_correct_after_B": already,
        "fix_targets_for_curate": len(fix_targets),
        "fix_targets": fix_targets,
    }
    rows.append(c_row)

    if curated_c:
        c_path = Path(curated_c).expanduser()
        if not c_path.exists():
            raise FileNotFoundError(f"curated-c model not found: {c_path}")
        c = validate(run_id, str(gold), kind, model_path=str(c_path))
        rows.append({"layer": "C_prime_after_fact_curation",
                     "model": str(c_path), **_pick(c, _METRICS)})

    out = {"run_id": run_id, "kind": kind, "gold": str(gold), "layers": rows}
    (d / "ablation.json").write_text(json.dumps(
        out, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    tsv = d / "ablation.tsv"
    with tsv.open("w", encoding="utf-8", newline="") as fh:
        fh.write("layer\tmodel\taccuracy\tf1\tmcc\tfacts_applied\t"
                 "covered\talready_correct\tfix_targets\n")
        for r in rows:
            fh.write("\t".join(str(r.get(k, "")) for k in (
                "layer", "model", "accuracy", "f1", "mcc",
                "facts_applied", "gold_conditions_covered_by_facts",
                "already_correct_after_B", "fix_targets_for_curate")) + "\n")

    out["report"] = str(d / "ablation.json")
    out["tsv"] = str(tsv)
    out["next_step"] = (
        "apply the fix targets via `gemflow review` + `gemflow curate` "
        "(save as model_curated_*.xml), then re-run with "
        "--curated-c <that model> to obtain the C' accuracy")
    return out
