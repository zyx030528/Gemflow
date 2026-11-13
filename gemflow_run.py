#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Terminal run: show defaults, ask Y/n, accept `key=value` overrides."""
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


def _pre_draft_checkpoint(rid: str, output_fn, input_fn, yes: bool) -> None:
    """Offer annotation import + pre-draft audit inside the same terminal run."""
    if yes:
        return
    if not _ask_yes_no(
            output_fn, "\n[draft checkpoint] 先做 eggNOG/InterPro 注释校正再 draft?", input_fn, False):
        return

    path = input_fn("注释文件路径（.emapper.annotations / InterPro .tsv，回车跳过导入）: ").strip()
    if path:
        from pathlib import Path
        p = Path(path).expanduser()
        if not p.exists():
            output_fn(f"file not found: {p}")
        elif p.name == "annotations.tsv":
            output_fn("using existing annotations.tsv")
        elif "emapper.annotations" in p.name:
            hits = input_fn("可选 .emapper.hits 路径（回车自动找）: ").strip()
            import gemflow_correct as gc
            output_fn(str(gc.import_eggnog_tsv(rid, str(p), hits_path=hits)))
        else:
            import gemflow_correct as gc
            output_fn(str(gc.import_interpro_tsv(rid, str(p))))

    import gemflow_pre_draft as pd
    rep = pd.run(w._run_dir(rid), 0)
    output_fn(
        f"pre-draft: candidates={rep.get('candidates')} "
        f"reactions={rep.get('candidate_reactions')} "
        f"low_quality={rep.get('low_quality')} "
        f"report={rep.get('report')}")
    if rep.get("error") or not rep.get("candidate_reactions"):
        return
    if not _ask_yes_no(output_fn, "应用这些候选改 status/bitscore?", input_fn, False):
        return
    rxns = input_fn("only-rxn（逗号分隔，回车=全部，建议先写少量）: ").strip()
    only = {x.strip() for x in rxns.split(",") if x.strip()} or None
    if only is None and not _ask_yes_no(
            output_fn, "未指定 only-rxn，确认全部 apply?", input_fn, False):
        return
    applied = pd.run(w._run_dir(rid), 1, only_rxns=only)
    output_fn(f"pre-draft applied: promoted={applied.get('promoted')}")


def run_interactive(genome: str, run_id: str = "", domain_hint: str = "",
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
            if question.get("stage") == "draft":
                _pre_draft_checkpoint(rid, output_fn, input_fn, yes)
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
    raise SystemExit("use: gemflow run GENOME")
