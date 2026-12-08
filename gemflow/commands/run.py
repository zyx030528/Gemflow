#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Terminal run: show defaults, ask Y/n, accept `key=value` overrides."""
from __future__ import annotations

import gzip
import json
import os
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

from gemflow.core import workflow as w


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


def _find_protein_faa(rid: str, output_fn, input_fn) -> Path | None:
    """Find/prepare the protein FASTA used by eggNOG-mapper."""
    d = w._run_dir(rid)
    for name in ("genome.faa", "annotation_input.faa"):
        if (d / name).exists():
            return d / name
    for name in ("genome.faa.gz", "genome.fna.gz"):
        p = d / name
        if p.exists():
            out = d / "annotation_input.faa"
            with gzip.open(p, "rb") as src, out.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            return out
    # protein input is copied to genome.fna; nucleotide input needs a .faa from gapseq
    p = d / "genome.fna"
    if p.exists():
        state = w._load_state(rid)
        raw = str(state.get("genome_input") or "").lower()
        if raw.endswith((".faa", ".faa.gz")):
            return p
    user = input_fn("蛋白 FASTA 路径（eggNOG 输入，回车跳过自动注释）: ").strip()
    return Path(user).expanduser() if user else None


def _run_eggnog(rid: str, threads: int, output_fn, input_fn) -> tuple[Path, Path] | None:
    d = w._run_dir(rid)
    faa = _find_protein_faa(rid, output_fn, input_fn)
    if faa is None or not faa.exists():
        output_fn("no protein FASTA; skip automatic eggNOG")
        return None

    data = Path(os.environ.get("GEMFLOW_DATA", str(Path.home() / "gemflow-data")))
    db = data / "eggnog"
    if not (db / "eggnog.db").exists():
        output_fn(f"eggNOG DB not found at {db}; skip automatic annotation")
        return None
    env = os.environ.get("GEMFLOW_EGGNOG_ENV", "eggnog")
    conda = shutil.which("conda") or str(Path.home() / "miniconda3/bin/conda")

    outdir = d / "eggnog"
    outdir.mkdir(exist_ok=True)
    prefix = outdir / "annotation"
    cmd = [
        conda, "run", "-n", env, "emapper.py",
        "-m", "diamond", "--itype", "proteins",
        "--data_dir", str(db),
        "-i", str(faa),
        "-o", str(prefix),
        "--cpu", str(max(1, int(threads))),
    ]
    output_fn("running: " + " ".join(cmd))
    proc = subprocess.run(cmd, text=True, capture_output=True)
    if proc.stdout:
        output_fn(proc.stdout[-2000:])
    if proc.returncode != 0:
        output_fn((proc.stderr or proc.stdout)[-2000:])
        output_fn("eggNOG-mapper failed; you can provide an existing TSV instead")
        return None
    ann = Path(str(prefix) + ".emapper.annotations")
    hits = Path(str(prefix) + ".emapper.hits")
    if not ann.exists():
        output_fn(f"expected output missing: {ann}")
        return None
    return ann, hits


def _pre_draft_checkpoint(rid: str, output_fn, input_fn, yes: bool,
                          threads: int = 8) -> None:
    """Offer annotation import + pre-draft audit inside the same terminal run."""
    if yes:
        return
    if not _ask_yes_no(
            output_fn, "\n[draft checkpoint] 先做 eggNOG/InterPro 注释校正再 draft?", input_fn, False):
        return

    ann_path = None
    hits_path = ""
    if _ask_yes_no(output_fn, "自动运行 eggNOG-mapper?（DB: $GEMFLOW_DATA/eggnog）", input_fn, True):
        made = _run_eggnog(rid, threads, output_fn, input_fn)
        if made:
            ann_path, hits_path = made
        else:
            output_fn("自动注释未完成，可以手工提供已有 TSV")
    if ann_path is None:
        path = input_fn("已有注释文件路径（.emapper.annotations / InterPro .tsv，回车跳过导入）: ").strip()
        if path:
            p = Path(path).expanduser()
            if not p.exists():
                output_fn(f"file not found: {p}")
            elif p.name == "annotations.tsv":
                output_fn("using existing annotations.tsv")
            elif "emapper.annotations" in p.name:
                ann_path = p
                hits_path = input_fn("可选 .emapper.hits 路径（回车自动找）: ").strip()
            else:
                from gemflow.commands import correct as gc
                output_fn(str(gc.import_interpro_tsv(rid, str(p))))
    if ann_path is not None:
        from gemflow.commands import correct as gc
        output_fn(str(gc.import_eggnog_tsv(
            rid, str(ann_path), hits_path=str(hits_path))))

    from gemflow.commands import pre_draft as pd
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


def watch_run(run_id: str, yes: bool = False, input_fn=input,
              output_fn=print, poll_interval: float = 30.0,
              stop_before: str = "") -> dict:
    """Drive an already started run through every interactive pause."""
    state = w._load_state(run_id)
    threads = int((state.get("config") or {}).get("threads") or 8)
    while True:
        status = w.status_run(run_id)
        if status.get("step") == "awaiting_input":
            question = status.get("question") or {}
            stage = question.get("stage", "")
            if stop_before and stage == stop_before:
                output_fn(f"stopped before {stop_before}; run_id={run_id}")
                return status
            if stage == "draft":
                _pre_draft_checkpoint(run_id, output_fn, input_fn, yes, threads)
            answers = _ask_fields(question, output_fn, input_fn, yes)
            w.continue_run(run_id, answers)
            continue
        if status.get("model") or status.get("step") in ("done", "analyzed"):
            output_fn(f"model: {status.get('model')}")
            return status
        if not status.get("running"):
            output_fn(f"stopped: {status.get('step')} | {status.get('log_tail', '')[-300:]}")
            return status
        stages = status.get("stages") or {}
        output_fn("stages: " + ", ".join(f"{k}={v}" for k, v in stages.items()))
        time.sleep(poll_interval)


def watch_status(run_id: str, output_fn=print, poll_interval: float = 30.0,
                 webhook: str = "") -> dict:
    """Poll a detached run and print only when its state changes."""
    last = None
    while True:
        status = w.status_run(run_id)
        stages = status.get("stages") or {}
        key = (status.get("step"), tuple(sorted(stages.items())),
               status.get("model"))
        if key != last:
            last = key
            output_fn(time.strftime("%H:%M:%S") + "  " +
                      ", ".join(f"{k}={v}" for k, v in stages.items()))
            if status.get("step") == "awaiting_input":
                q = status.get("question") or {}
                output_fn(f"awaiting input: {q.get('stage')} — run: gemflow resume {run_id}")
            if status.get("model"):
                output_fn(f"model: {status['model']}")
            if status.get("failed_stages"):
                output_fn(f"failed: {status['failed_stages']}")
        if status.get("step") == "awaiting_input" or status.get("model") \
                or status.get("step") in ("done", "analyzed") \
                or status.get("failed_stages") or not status.get("running"):
            out = w._run_dir(run_id) / "notification.json"
            out.write_text(json.dumps(status, ensure_ascii=False, indent=2,
                                      default=str), encoding="utf-8")
            if webhook:
                try:
                    req = urllib.request.Request(
                        webhook,
                        data=json.dumps({"run_id": run_id, "step": status.get("step"),
                                         "stages": stages, "model": status.get("model")},
                                        ensure_ascii=False).encode("utf-8"),
                        headers={"Content-Type": "application/json"})
                    urllib.request.urlopen(req, timeout=10).read()
                except Exception as exc:
                    output_fn(f"webhook failed: {exc}")
            return status
        time.sleep(poll_interval)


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
    w.start_run(rid)
    return watch_run(rid, yes, input_fn, output_fn, poll_interval)


if __name__ == "__main__":
    raise SystemExit("use: gemflow run GENOME")
