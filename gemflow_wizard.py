#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Terminal wizard: show defaults, ask Y/n, accept `key=value` overrides."""
from __future__ import annotations

import time

import gemflow_workflow as w


def parse_overrides(text: str) -> dict:
    """Parse `bitscore=150 threads=8 pathways=all` or comma-separated form."""
    out = {}
    for token in str(text or "").replace(",", " ").split():
        if "=" not in token:
            continue
        key, value = token.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            out[key] = value
    return out


def _coerce(value, field_type):
    if field_type == "number":
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return value
    return value


def _ask_yes_no(output, prompt: str, input_fn, default: bool = True) -> bool:
    suffix = "[Y/n]" if default else "[y/N]"
    try:
        raw = input_fn(f"{prompt} {suffix}: ").strip().lower()
    except EOFError:
        return default
    if not raw:
        return default
    return raw in ("y", "yes", "是", "好", "1")


def _ask_fields(question: dict, output, input_fn, yes: bool) -> dict:
    fields = question.get("fields") or []
    output(f"\n[{question.get('title', question.get('stage', 'step'))}]")
    for f in fields:
        output(f"  {f.get('label', f.get('key'))}: {f.get('default', '')}")
    if yes or not fields:
        return {}
    if _ask_yes_no(output, "Use these defaults?", input_fn, True):
        return {}
    line = input_fn("override (e.g. bitscore=150 threads=8): ")
    raw = parse_overrides(line)
    answers = {}
    by_key = {f.get("key"): f for f in fields}
    for key, value in raw.items():
        if key in by_key:
            answers[key] = _coerce(value, by_key[key].get("type", "text"))
        else:
            output(f"  ignored unknown field: {key}")
    return answers


def run_wizard(genome: str, run_id: str = "", domain_hint: str = "",
               yes: bool = False, input_fn=input, output_fn=print,
               poll_interval: float = 30.0) -> dict:
    init = w.init_run(genome, domain_hint, run_id)
    rid = init["run_id"]
    output_fn(f"run_id: {rid}")
    output_fn(f"genome: {init.get('genome_path')}")

    # Initial config questions (domain/profile/bitscore/pathways/medium/threads)
    cfg_answers = {}
    for q in init.get("questions") or []:
        defaults = {q.get("key"): q.get("default")}
        if not (yes or _ask_yes_no(output_fn, f"{q.get('prompt')} = {q.get('default')!r}?", input_fn, True)):
            line = input_fn("value: ")
            cfg_answers.update(parse_overrides(line) or {q.get("key"): line.strip()})
        else:
            cfg_answers.update(defaults)

    profile = cfg_answers.get("profile") or init.get("suggested_profile") or "heterotroph_glucose"
    w.configure_run(
        rid,
        domain=cfg_answers.get("domain") or "Bacteria",
        bitscore=int(cfg_answers.get("bitscore") or 200),
        pathways=cfg_answers.get("pathways") or "all",
        medium=cfg_answers.get("medium") or "auto",
        threads=int(cfg_answers.get("threads") or 0),
        profile=profile,
        interactive=True,
    )
    output_fn("config written; starting interactive pipeline")

    result = w.start_run(rid)
    while True:
        status = w.status_run(rid)
        if status.get("step") == "awaiting_input":
            question = status.get("question") or {}
            answers = _ask_fields(question, output_fn, input_fn, yes)
            result = w.continue_run(rid, answers)
            continue
        if status.get("model") or status.get("step") in ("done", "analyzed"):
            output_fn(f"model: {status.get('model')}")
            return status
        if not status.get("running") and status.get("step") != "awaiting_input":
            output_fn(f"stopped: {status.get('step')} | {status.get('log_tail', '')[-300:]}")
            return status
        stages = status.get("stages") or {}
        output_fn("stages: " + ", ".join(f"{k}={v}" for k, v in stages.items()))
        time.sleep(poll_interval)


if __name__ == "__main__":
    raise SystemExit("use: gemflow wizard GENOME")
