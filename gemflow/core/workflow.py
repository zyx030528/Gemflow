#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow conversational workflow backend.

Stateful, staged orchestration for the gemflow MCP plugin:
  init -> configure -> start (detached gapseq) -> status/logs
       -> analyze (gemflow probes) -> curate -> report

Every run lives under <gemflow-mcp>/runs/<run_id>/ with:
  gemflow_state.json, gapseq_config.yaml, gapseq_run.sh,
  stage_*.status/.done/.rc, gapseq.log, logs/*.log,
  model.xml (or model_curated_*.xml), analysis/*.tsv, curation_log.md,
  literature_facts.json, report.md

All deterministic computation reuses the existing gemflow package; this module
only orchestrates, persists state, and launches/supervises gapseq jobs
(WSL on Windows, direct shell on Linux).
"""
from __future__ import annotations

import gzip
import json
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
import urllib.request
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

PROJECT = Path(os.environ.get("GEMFLOW_HOME", str(Path(__file__).resolve().parent))).resolve()
IS_WIN = os.name == "nt"
RUNS = Path(os.environ.get("GEMFLOW_RUNS", str(PROJECT / "runs")))
WSL = ["wsl.exe", "-d", "Ubuntu", "--"]  # 仅 Windows 使用
ACCESSION_RE = re.compile(r"^GC[AF]_\d+\.\d+$")


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _wsl_path(path: str | Path) -> str:
    p = Path(path).resolve()
    s = str(p)
    if len(s) >= 2 and s[1] == ":":
        return "/mnt/" + s[0].lower() + s[2:].replace("\\", "/")
    return s.replace("\\", "/")


def _local_path(path: str | Path) -> Path:
    """Accept a Windows drive path or a WSL /mnt/<drive> path on either OS."""
    s = str(path)
    if IS_WIN:
        m = re.match(r"^/mnt/([A-Za-z])/(.*)$", s)
        if m:
            return Path(f"{m.group(1).upper()}:\\" + m.group(2).replace("/", "\\"))
        return Path(s)
    if len(s) >= 2 and s[1] == ":":
        return Path("/mnt/" + s[0].lower() + s[2:].replace("\\", "/"))
    return Path(s)


def _run_roots() -> list[Path]:
    """RUNS first, then the two conventional locations (read-only fallback)."""
    roots = [RUNS]
    for p in (Path.home() / "gemflow-runs", PROJECT / "runs"):
        if p not in roots:
            roots.append(p)
    return roots


def _run_dir(run_id: str, create: bool = True) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", run_id or ""):
        raise ValueError("run_id must match [A-Za-z0-9._-]{1,80}")
    primary = RUNS / run_id
    if create:
        if primary.exists():
            return primary
        for root in _run_roots()[1:]:
            d = root / run_id
            if d.exists():
                return d
        primary.mkdir(parents=True, exist_ok=True)
        return primary
    # read-only lookup: do NOT create an empty directory on a wrong root
    for root in _run_roots():
        d = root / run_id
        if d.exists():
            return d
    return primary


def _state_path(run_id: str) -> Path:
    return _run_dir(run_id, create=False) / "gemflow_state.json"


def _load_state(run_id: str) -> dict:
    p = _state_path(run_id)
    if not p.exists():
        roots = ", ".join(str(r) for r in _run_roots())
        raise ValueError(f"unknown run_id: {run_id} (searched: {roots})")
    return json.loads(p.read_text(encoding="utf-8"))


def _save_state(run_id: str, state: dict) -> None:
    p = _state_path(run_id)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def _wsl_run(cmd: str, timeout: int = 60) -> subprocess.CompletedProcess:
    if IS_WIN:
        return subprocess.run(WSL + ["bash", "-c", cmd], capture_output=True,
                              text=True, timeout=timeout)
    return subprocess.run(["bash", "-c", cmd], capture_output=True,
                          text=True, timeout=timeout)


def _pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    if not IS_WIN:
        try:
            stat = Path(f"/proc/{int(pid)}/stat").read_text(encoding="utf-8", errors="replace")
            state = stat.split()[2]
            return state not in ("Z", "X")  # zombie/dead 不算 running
        except FileNotFoundError:
            return False
        except Exception:
            pass
        try:
            os.kill(int(pid), 0)
            return True
        except ProcessLookupError:
            return False
        except Exception:
            pass  # 权限等异常时退回 shell 探测
    try:
        r = _wsl_run(f"ps -o stat= -p {int(pid)} 2>/dev/null", timeout=15)
        st = (r.stdout or "").strip()
        if st:
            return not st.startswith("Z")  # zombie 不算 running
        return False
    except Exception:
        return False


def _win_pid_alive(pid: int | None) -> bool:
    """Windows-side wsl.exe 进程存活检查（只在 Windows 上有意义）。"""
    if not pid or not IS_WIN:
        return False
    try:
        r = subprocess.run(["tasklist", "/FI", f"PID eq {int(pid)}", "/NH"],
                           capture_output=True, text=True, timeout=10)
        return str(int(pid)) in (r.stdout or "")
    except Exception:
        return False


def _tail(path: Path, lines: int = 60) -> str:
    if not path.exists():
        return ""
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return ""
    return "\n".join(content[-max(1, lines):])


def _genome_id(path: str | Path) -> str:
    name = Path(path).name
    if name.endswith(".gz"):
        name = name[:-3]
    return name.rsplit(".", 1)[0]


def _default_run_id(genome: str) -> str:
    """Use the input file stem, with _2/_3 suffixes if the run already exists."""
    base = _genome_id(genome) or "run"
    if not (RUNS / base).exists():
        return base
    for i in range(2, 1000):
        cand = f"{base}_{i}"
        if not (RUNS / cand).exists():
            return cand
    return f"{base}_{datetime.now():%Y%m%d_%H%M%S}"


# ---------------------------------------------------------------------------
# genome acquisition
# ---------------------------------------------------------------------------
def _download_accession(acc: str, dest: Path) -> Path:
    url = ("https://api.ncbi.nlm.nih.gov/datasets/v2alpha/genome/accession/"
           f"{acc}/download?include_annotation_type=GENOME_FASTA")
    req = urllib.request.Request(url, headers={"User-Agent": "gemflow/1.0"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        blob = resp.read()
    zpath = dest.with_suffix(".zip")
    zpath.write_bytes(blob)
    with zipfile.ZipFile(zpath) as zf:
        members = [m for m in zf.namelist() if m.endswith(".fna")]
        if not members:
            raise RuntimeError(f"NCBI download for {acc} contained no .fna")
        with zf.open(members[0]) as src, dest.open("wb") as out:
            shutil.copyfileobj(src, out)
    zpath.unlink(missing_ok=True)
    return dest


def _prepare_genome(genome: str, run_dir: Path) -> Path:
    g = (genome or "").strip()
    if not g:
        raise ValueError("genome is required (local .fna path or NCBI accession)")
    src = Path(g).expanduser()
    dest = run_dir / "genome.fna"
    if src.exists():
        if src.suffix.lower() == ".gz":
            with gzip.open(src, "rb") as fin, dest.open("wb") as fout:
                shutil.copyfileobj(fin, fout)
        else:
            shutil.copyfile(src, dest)
        return dest
    if ACCESSION_RE.fullmatch(g):
        return _download_accession(g, dest)
    raise ValueError(f"genome not found and not an NCBI accession: {g}")


# ---------------------------------------------------------------------------
# init / configure
# ---------------------------------------------------------------------------
def init_run(genome: str, domain_hint: str = "", run_id: str = "") -> dict:
    rid = run_id or _default_run_id(genome)
    d = _run_dir(rid)
    genome_path = _prepare_genome(genome, d)

    ident: dict[str, Any] = {}
    hint = (domain_hint or "").strip()
    if hint:
        try:
            from gemflow.identify import identify_organism
            ident = identify_organism(genome_fna=str(genome_path), domain_hint=hint)
        except Exception as exc:  # identification is best-effort
            ident = {"error": f"{type(exc).__name__}: {exc}"}
    else:
        ident = {"note": "no domain_hint; ask the user (or use gtdb/16S) before gapseq"}

    domain = ident.get("domain") or (hint.lower() if hint.lower() in ("bacteria", "archaea") else None)
    profile = ident.get("suggested_profile")
    if not profile:
        profile = "heterotroph_glucose" if domain != "archaea" else "peptide_fermenter"

    state = {
        "run_id": rid,
        "created_at": _now(),
        "step": "initialized",
        "genome_input": genome,
        "genome_path": str(genome_path),
        "genome_wsl": _wsl_path(genome_path),
        "genome_id": _genome_id(genome_path),
        "domain": domain,
        "profile_suggestion": profile,
        "identification": ident,
        "questions": [
            {"key": "domain", "prompt": "域（Bacteria / Archaea / auto）",
             "default": domain or "auto", "choices": ["Bacteria", "Archaea", "auto"]},
            {"key": "profile", "prompt": "gemflow profile",
             "default": profile, "choices": ["heterotroph_glucose", "methanogen_h2", "peptide_fermenter"]},
            {"key": "bitscore", "prompt": "gapseq find bitscore 阈值", "default": 200},
            {"key": "pathways", "prompt": "gapseq 通路范围（all 或关键词）", "default": "all"},
            {"key": "medium", "prompt": "培养基（auto 或 medium.csv 路径）", "default": "auto"},
            {"key": "threads", "prompt": "线程数（0 = 自动，最多 16）", "default": 0},
        ],
        "next_step": "gemflow_configure",
    }
    _save_state(rid, state)
    return {
        "run_id": rid,
        "genome_path": str(genome_path),
        "genome_id": state["genome_id"],
        "identification": ident,
        "suggested_profile": profile,
        "questions": state["questions"],
        "next_step": "Ask the user these questions, then call gemflow_configure",
    }


def configure_run(run_id: str, domain: str = "auto", bitscore: int = 200,
                  pathways: str = "all", medium: str = "auto",
                  threads: int = 0, profile: str = "",
                  auto_promote: bool = False, interactive: bool = False,
                  gapseq_verbose: int = 0, pathway_db: str = "all") -> dict:
    state = _load_state(run_id)
    d = _run_dir(run_id)
    domain = (domain or "auto").strip()
    if domain.lower() in ("bacteria", "archaea"):
        domain = domain.capitalize()
    if domain not in ("Bacteria", "Archaea", "auto"):
        raise ValueError("domain must be Bacteria, Archaea, or auto")

    threads = int(threads or 0)
    if threads <= 0:
        # 16 is the stable ceiling for gapseq find on this machine; 30 threads
        # previously crashed tblastn with a segmentation fault.
        threads = min(16, max(1, (os.cpu_count() or 4) - 2))
    if threads > 64:
        raise ValueError("threads must be <= 64")

    prof = (profile or state.get("profile_suggestion") or
            ("heterotroph_glucose" if domain != "Archaea" else "peptide_fermenter")).strip()
    medium = (medium or "auto").strip()

    cfg = {
        "run_id": run_id,
        "genome": state["genome_wsl"],
        "genome_id": state["genome_id"],
        "domain": domain,
        "bitscore": int(bitscore),
        "pathways": str(pathways or "all").strip(),
        "pathway_db": str(pathway_db or "all").strip(),
        "medium": medium,
        "threads": threads,
        "profile": prof,
        "auto_promote": bool(auto_promote),
        "interactive": bool(interactive),
        "gapseq_verbose": int(gapseq_verbose),
        "out_dir": _wsl_path(d),
    }
    cfg_path = d / "gapseq_config.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")

    state.update({
        "step": "configured",
        "config": cfg,
        "config_path": str(cfg_path),
        "profile": prof,
        "domain": domain if domain != "auto" else state.get("domain"),
        "next_step": "gemflow_start",
    })
    _save_state(run_id, state)
    return {"run_id": run_id, "config": cfg, "config_path": str(cfg_path),
            "next_step": "Call gemflow_start to launch the detached gapseq job"}


# ---------------------------------------------------------------------------
# staged gapseq runner
# ---------------------------------------------------------------------------
def _runner_script(cfg: dict) -> str:
    rid = cfg["run_id"]
    genome = cfg["genome"]
    gid = cfg["genome_id"]
    medium = cfg["medium"]
    medium_line = ""
    if medium and medium.lower() not in ("auto", "none", ""):
        src = Path(medium)
        if src.exists():
            dst = _run_dir(rid) / "medium.csv"
            shutil.copyfile(src, dst)
            medium_line = f'MEDIUM_FILE="{_wsl_path(dst)}"'
        else:
            medium_line = f'MEDIUM_FILE="{medium}"'
    else:
        medium_line = 'MEDIUM_FILE=""'

    return f"""#!/usr/bin/env bash
set -uo pipefail
# 并发安全：先直接把 gapseq 环境的 bin 加进 PATH，避免多个 run 同时
# `conda activate` 抢 conda 锁导致 "cannot activate gapseq env"
for GD in \\
  "$HOME/miniconda3/envs/gapseq2/bin" \\
  "$HOME/miniforge3/envs/gapseq2/bin" \\
  "$HOME/miniconda3/envs/gapseq/bin" \\
  "$HOME/miniforge3/envs/gapseq/bin"; do
  if [ -x "$GD/gapseq" ]; then export PATH="$GD:$PATH"; break; fi
done
if ! command -v gapseq >/dev/null 2>&1; then
  for CF in \\
    "$(command -v conda >/dev/null 2>&1 && conda info --base 2>/dev/null)/etc/profile.d/conda.sh" \\
    "$HOME/miniconda3/etc/profile.d/conda.sh" \\
    "$HOME/miniforge3/etc/profile.d/conda.sh" \\
    "$HOME/anaconda3/etc/profile.d/conda.sh"; do
    if [ -n "$CF" ] && [ -f "$CF" ]; then
      source "$CF"
      if conda activate gapseq2 2>/dev/null; then break; fi
      if conda activate gapseq 2>/dev/null; then break; fi
    fi
  done
fi
if ! command -v gapseq >/dev/null 2>&1; then echo "cannot activate gapseq env" >&2; exit 1; fi
export LC_ALL=C.UTF-8

RUN_DIR={shlex.quote(cfg["out_dir"])}
GENOME={shlex.quote(genome)}
ID={shlex.quote(gid)}
DOMAIN={shlex.quote(cfg["domain"])}
BITSCORE={int(cfg["bitscore"])}
PATHWAYS={shlex.quote(cfg["pathways"])}
PATHWAY_DB={shlex.quote(cfg.get("pathway_db", "all"))}
THREADS={int(cfg["threads"])}
AUTO_PROMOTE={1 if cfg.get("auto_promote") else 0}
INTERACTIVE={1 if cfg.get("interactive") else 0}
GVERBOSE={int(cfg.get("gapseq_verbose", 0))}
DRAFT_B={shlex.quote(str(cfg.get("draft_b", "auto")))}
FILL_BCORE={int(cfg.get("fill_bcore", 50))}
{medium_line}

cd "$RUN_DIR" || exit 1
mkdir -p logs
echo $$ > gapseq.pid

stage_done() {{
  [ -f "stage_${{1}}.done" ] && [ -s "$2" ]
}}

run_stage() {{
  local name="$1"; shift
  echo running > "stage_${{name}}.status"
  date +%s > "stage_${{name}}.start"
  "$@" > "logs/${{name}}.log" 2>&1
  local rc=$?
  date +%s > "stage_${{name}}.end"
  echo "$rc" > "stage_${{name}}.rc"
  if [ "$rc" -eq 0 ]; then
    echo done > "stage_${{name}}.status"
    touch "stage_${{name}}.done"
    return 0
  fi
  echo failed > "stage_${{name}}.status"
  return "$rc"
}}

pause_after() {{
  if [ "$INTERACTIVE" = "1" ]; then
    echo "$1" > interactive.pause
    echo "[pause] $1 done; awaiting user input" | tee -a gapseq.log
    exit 0
  fi
}}

echo "[$(date '+%F %T')] gemflow gapseq start (threads=$THREADS)" | tee -a gapseq.log

if stage_done find "$ID-all-Reactions.tbl"; then
  echo "[skip] find"
else
  run_stage find gapseq find -O -v "$GVERBOSE" -b "$BITSCORE" -p "$PATHWAYS" -l "$PATHWAY_DB" -t "$DOMAIN" -K "$THREADS" "$GENOME" || exit 1
  [ -s "$ID-all-Reactions.tbl" ] && [ -s "$ID-all-Pathways.tbl" ] || {{ echo failed > stage_find.status; exit 1; }}
  pause_after find
fi

if stage_done find-transport "$ID-Transporter.tbl"; then
  echo "[skip] find-transport"
else
  run_stage find-transport gapseq find-transport -v "$GVERBOSE" -b "$BITSCORE" "$GENOME" || exit 1
  [ -s "$ID-Transporter.tbl" ] || {{ echo failed > stage_find-transport.status; exit 1; }}
  pause_after find-transport
fi

if [ -f "gemflow_pre_draft.py" ]; then
  if [ -f "stage_pre-draft.done" ]; then
    echo "[skip] pre-draft"
  else
    run_stage pre-draft python3 gemflow_pre_draft.py --run-dir "$RUN_DIR" --auto-promote "$AUTO_PROMOTE" || exit 1
  fi
fi

if stage_done draft "$ID-draft.RDS"; then
  echo "[skip] draft"
else
  run_stage draft gapseq draft -r "$ID-all-Reactions.tbl" -t "$ID-Transporter.tbl" -u "$BITSCORE" -l 100 -p "$ID-all-Pathways.tbl" -b "$DRAFT_B" || exit 1
  [ -s "$ID-draft.RDS" ] || {{ echo failed > stage_draft.status; exit 1; }}
  pause_after draft
fi

if [ -n "$MEDIUM_FILE" ] && [ -s "$MEDIUM_FILE" ]; then
  if [ -f stage_medium.done ]; then
    echo "[skip] medium (user file)"
  else
    if [ "$MEDIUM_FILE" != "$RUN_DIR/$ID-medium.csv" ]; then cp -f "$MEDIUM_FILE" "$ID-medium.csv"; fi
    echo "[skip] medium (user file)"
    echo done > stage_medium.status; touch stage_medium.done
    pause_after medium
  fi
elif stage_done medium "$ID-medium.csv"; then
  echo "[skip] medium"
else
  run_stage medium gapseq medium -m "./$ID-draft.RDS" -p "$ID-all-Pathways.tbl" || exit 1
  [ -s "$ID-medium.csv" ] || {{ echo failed > stage_medium.status; exit 1; }}
  pause_after medium
fi

if stage_done fill "model.xml"; then
  echo "[skip] fill"
else
  run_stage fill gapseq fill -m "./$ID-draft.RDS" -n "$ID-medium.csv" -b "$FILL_BCORE" || exit 1
  XML=$(ls -1t *.xml 2>/dev/null | grep -v -- '-draft' | head -1)
  [ -n "$XML" ] && cp -f "$XML" model.xml
  [ -s model.xml ] || {{ echo failed > stage_fill.status; exit 1; }}
  pause_after fill
fi

echo "[$(date '+%F %T')] gemflow gapseq done" | tee -a gapseq.log
echo done > gapseq.done
"""


INTERACTIVE_ORDER = ["find", "find-transport", "draft", "medium", "fill", "analyze"]


def _next_stage(stage: str) -> str:
    try:
        return INTERACTIVE_ORDER[INTERACTIVE_ORDER.index(stage) + 1]
    except (ValueError, IndexError):
        return "analyze"


def _question_for(stage: str, cfg: dict) -> dict:
    if stage == "find":
        return {
            "id": "find", "stage": "find", "title": "find：数据库与搜索参数",
            "fields": [
                {"key": "domain", "label": "数据库 / 域", "type": "choice",
                 "choices": ["Bacteria", "Archaea"], "default": cfg.get("domain", "Bacteria")},
                {"key": "bitscore", "label": "bitscore 阈值", "type": "number",
                 "default": cfg.get("bitscore", 200)},
                {"key": "pathways", "label": "pathways（all 或关键词）", "type": "text",
                 "default": cfg.get("pathways", "all")},
                {"key": "threads", "label": "线程数（最多 16）", "type": "number",
                 "default": cfg.get("threads", 16)},
            ],
        }
    if stage == "find-transport":
        return {
            "id": "find-transport", "stage": "find-transport",
            "title": "find-transport：转运蛋白",
            "fields": [
                {"key": "bitscore", "label": "转运蛋白 bitscore", "type": "number",
                 "default": cfg.get("bitscore", 200)},
            ],
        }
    if stage == "draft":
        return {
            "id": "draft", "stage": "draft", "title": "draft：核心反应阈值",
            "fields": [
                {"key": "draft_b", "label": "draft -b", "type": "choice",
                 "choices": ["auto", "50", "100"], "default": cfg.get("draft_b", "auto")},
            ],
        }
    if stage == "medium":
        current = str(cfg.get("medium") or "auto")
        is_upload = current.lower() not in ("auto", "none", "")
        return {
            "id": "medium", "stage": "medium",
            "title": f"medium：培养基（当前：{current}）",
            "fields": [
                {"key": "medium", "label": "培养基来源（保留当前值 / 改为 auto / 改为 upload）",
                 "type": "choice", "choices": ["auto", "upload"],
                 "default": "upload" if is_upload else "auto"},
                {"key": "medium_file", "label": "medium.csv 的完整路径",
                 "type": "text", "default": current if is_upload else ""},
            ],
        }
    if stage == "fill":
        return {
            "id": "fill", "stage": "fill", "title": "fill：gap-fill 参数",
            "fields": [
                {"key": "fill_bcore", "label": "fill -b（bcore）", "type": "number",
                 "default": cfg.get("fill_bcore", 50)},
            ],
        }
    return {
        "id": "analyze", "stage": "analyze", "title": "analyze：下游探针",
        "fields": [
            {"key": "analyses", "label": "要跑的探针（逗号分隔）", "type": "text",
             "default": "substrate_screen,auxotrophy_dropone,fva,knockout_essential,thermo"},
        ],
    }


def _pause_path(d: Path) -> Path:
    return d / "interactive.pause"


def _read_pause(d: Path) -> str:
    p = _pause_path(d)
    return p.read_text(encoding="utf-8").strip() if p.exists() and p.stat().st_size else ""


def _clear_pause(d: Path) -> None:
    _pause_path(d).unlink(missing_ok=True)


def _apply_answers(cfg: dict, stage: str, answers: dict) -> dict:
    answers = answers or {}
    if stage == "find":
        if answers.get("domain"):
            cfg["domain"] = str(answers["domain"]).capitalize()
        for key in ("bitscore", "threads"):
            if answers.get(key) not in (None, ""):
                cfg[key] = int(answers[key])
        if answers.get("pathways"):
            cfg["pathways"] = str(answers["pathways"])
    elif stage == "find-transport":
        if answers.get("bitscore") not in (None, ""):
            cfg["bitscore"] = int(answers["bitscore"])
    elif stage == "draft":
        cfg["draft_b"] = str(answers.get("draft_b") or "auto")
    elif stage == "medium":
        mode = answers.get("medium")
        path = answers.get("medium_file")
        # Empty answers mean "keep the configured medium"; never silently
        # reset a user-provided CSV to auto.
        if mode is None and not path:
            return cfg
        if mode == "upload" or (mode is None and path):
            if path:
                cfg["medium"] = str(path)
        else:
            cfg["medium"] = "auto"
    elif stage == "fill":
        if answers.get("fill_bcore") not in (None, ""):
            cfg["fill_bcore"] = int(answers["fill_bcore"])
    return cfg


def continue_run(run_id: str, answers: dict | None = None) -> dict:
    """Interactive mode: answer the pending question and run the next stage."""
    state = _load_state(run_id)
    d = _run_dir(run_id)
    cfg = state.get("config") or {}
    answers = answers or {}

    pause = _read_pause(d)
    if not (d / "stage_find.done").exists():
        stage = "find"
    elif pause:
        stage = _next_stage(pause)
    elif state.get("question"):
        stage = state["question"].get("stage", "find")
    else:
        return {"run_id": run_id, "status": "nothing_to_continue",
                "next_step": "call gemflow_status"}

    if stage == "analyze":
        _clear_pause(d)
        analyses = [x.strip() for x in str(
            answers.get("analyses") or "substrate_screen,auxotrophy_dropone,fva,knockout_essential,thermo"
        ).split(",") if x.strip()]
        state.update({"step": "analyzing", "question": None, "next_step": "gemflow_analyze"})
        _save_state(run_id, state)
        result = analyze_run(run_id, analyses)
        state = _load_state(run_id)
        state.update({"step": "analyzed", "question": None,
                      "next_step": "gemflow_report; review analysis cards"})
        _save_state(run_id, state)
        return {"run_id": run_id, "status": "analyzed", "stage": "analyze",
                "analysis": result}

    cfg = _apply_answers(cfg, stage, answers)
    cfg_path = d / "gapseq_config.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")
    _clear_pause(d)
    state.update({"config": cfg, "config_path": str(cfg_path),
                  "step": "configured", "question": None,
                  "next_step": "gemflow_start"})
    _save_state(run_id, state)
    return start_run(run_id, skip_question=True)


def start_run(run_id: str, skip_question: bool = False) -> dict:
    state = _load_state(run_id)
    cfg = state.get("config")
    if not cfg:
        raise ValueError("run is not configured; call gemflow_configure first")
    d = _run_dir(run_id)
    (d / "logs").mkdir(exist_ok=True)

    if cfg.get("interactive") and not skip_question:
        pause = _read_pause(d)
        if pause:
            nxt = _next_stage(pause)
            question = _question_for(nxt, cfg)
            state.update({"step": "awaiting_input", "question": question,
                          "next_step": "gemflow_continue"})
            _save_state(run_id, state)
            return {"run_id": run_id, "status": "awaiting_input",
                    "completed_stage": pause, "question": question,
                    "next_step": "gemflow_continue"}
        if not (d / "stage_find.done").exists():
            question = _question_for("find", cfg)
            state.update({"step": "awaiting_input", "question": question,
                          "next_step": "gemflow_continue"})
            _save_state(run_id, state)
            return {"run_id": run_id, "status": "awaiting_input",
                    "question": question, "next_step": "gemflow_continue"}

    if (d / "gapseq.done").exists():
        return {"run_id": run_id, "status": "already_done",
                "model": str(d / "model.xml"), "next_step": "gemflow_analyze"}

    old_pid = None
    pid_file = d / "gapseq.pid"
    if pid_file.exists():
        try:
            old_pid = int(pid_file.read_text().strip())
        except Exception:
            old_pid = None
    if _pid_alive(old_pid):
        return {"run_id": run_id, "status": "already_running", "pid": old_pid,
                "log": str(d / "gapseq.log"), "next_step": "poll gemflow_status"}

    pid_file.unlink(missing_ok=True)
    script = d / "gapseq_run.sh"
    script.write_text(_runner_script(cfg), encoding="utf-8", newline="\n")
    pre_src = Path(__file__).with_name("gemflow_pre_draft.py")
    if pre_src.exists():
        shutil.copy2(pre_src, d / "gemflow_pre_draft.py")

    log_path = d / "gapseq.log"
    logf = open(log_path, "ab")
    if IS_WIN:
        cmd = ["wsl.exe", "-d", "Ubuntu", "--", "bash", "-lc",
               f"cd {shlex.quote(_wsl_path(d))} && exec bash gapseq_run.sh"]
        creationflags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=logf,
                                stderr=subprocess.STDOUT, creationflags=creationflags)
    else:
        proc = subprocess.Popen(["bash", "gapseq_run.sh"], cwd=str(d),
                                stdin=subprocess.DEVNULL, stdout=logf,
                                stderr=subprocess.STDOUT, start_new_session=True)
    logf.close()
    (d / "wsl.pid").write_text(str(proc.pid), encoding="utf-8")

    pid = None
    for _ in range(50):
        if pid_file.exists():
            try:
                pid = int(pid_file.read_text(encoding="utf-8").strip())
                break
            except Exception:
                pass
        time.sleep(0.2)
    if pid is None:
        pr = _wsl_run("pgrep -f 'bash gapseq_run.sh' | head -1", timeout=15)
        if (pr.stdout or "").strip().isdigit():
            pid = int(pr.stdout.strip().splitlines()[-1])
            pid_file.write_text(str(pid), encoding="utf-8")
    if pid is None:
        raise RuntimeError("failed to launch gapseq: no Linux PID appeared; see gapseq.log")

    state.update({"step": "gapseq_running", "job_pid": pid, "wsl_pid": proc.pid,
                  "started_at": _now(), "gapseq_log": str(log_path),
                  "next_step": "poll gemflow_status; meanwhile do literature research"})
    _save_state(run_id, state)
    return {"run_id": run_id, "status": "started", "pid": pid,
            "log": str(d / "gapseq.log"), "config": cfg,
            "next_step": "Poll gemflow_status; in parallel collect literature facts and call gemflow_save_facts"}


# ---------------------------------------------------------------------------
# status / logs / cancel
# ---------------------------------------------------------------------------
def _stage_status(d: Path, name: str) -> str:
    p = d / f"stage_{name}.status"
    return p.read_text(encoding="utf-8").strip() if p.exists() else "pending"


def _active_log(d):
    """Newest log that actually contains gapseq's per-step output."""
    cands = []
    try:
        cands += list(d.glob("logs/*.log"))
        cands += list(d.glob("*find_aligner.log"))
        cands += [p for p in d.glob("*.log") if p.name != "gapseq.log"]
    except Exception:
        return None
    cands = [p for p in cands if p.is_file()]
    if not cands:
        return None
    return max(cands, key=lambda p: p.stat().st_mtime)


def _log_progress(d) -> dict:
    """Parse the current item + [i/n] progress out of the newest stage log.

    gapseq keeps per-reaction detail in logs/<stage>.log and
    *-find_aligner.log; gapseq.log only holds wrapper lines.
    """
    out: dict = {}
    path = _active_log(d)
    if path is None:
        path = d / "gapseq.log"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    except Exception:
        return out
    if not lines:
        return out
    out["source"] = str(path)
    out["current_line"] = lines[-1][-160:]
    for ln in reversed(lines[-800:]):
        m = re.search(r"\[(\d+)\s*/\s*(\d+)\]", ln)
        if m:
            done, total = int(m.group(1)), int(m.group(2))
            out.update(done=done, total=total,
                       pct=round(100.0 * done / max(1, total), 1),
                       line=ln[-160:])
            break
    if "done" not in out:
        for ln in reversed(lines[-800:]):
            m = re.search(r"(\d+)\s*/\s*(\d+)", ln)
            if m and int(m.group(2)) > 1:
                out.update(done=int(m.group(1)), total=int(m.group(2)),
                           pct=round(100.0 * int(m.group(1)) /
                                     int(m.group(2)), 1),
                           line=ln[-160:])
                break
    return out


def status_run(run_id: str, lines: int = 30) -> dict:
    state = _load_state(run_id)
    d = _run_dir(run_id, create=False)
    stages = ["find", "find-transport", "draft", "medium", "fill"]
    st = {name: _stage_status(d, name) for name in stages}
    pid = state.get("job_pid")
    wsl_pid = state.get("wsl_pid")
    running = _pid_alive(pid) or _win_pid_alive(wsl_pid)
    model = _local_path(state.get("model_path") or (d / "model.xml"))
    done = (d / "gapseq.done").exists() or model.exists()
    failed = [name for name, value in st.items() if value == "failed"]
    pause = _read_pause(d)
    cfg = state.get("config") or {}
    stalled = [] if running else [n for n, v in st.items() if v == "running"]

    if pause and not failed and not running:
        nxt = "gemflow_continue"
        question = _question_for(_next_stage(pause), cfg)
    elif state.get("step") == "awaiting_input" and state.get("question") and not failed and not running:
        nxt = "gemflow_continue"
        question = state["question"]
    elif state.get("step") == "initialized":
        question = None
        nxt = "gemflow_configure"
    elif not state.get("config"):
        question = None
        nxt = "gemflow_configure"
    elif state.get("step") == "configured":
        question = None
        nxt = "gemflow_start"
    elif failed:
        question = None
        nxt = "inspect gemflow_logs; fix and call gemflow_start to resume"
    elif stalled:
        question = None
        nxt = ("gemflow_start (resume stalled stage: "
               + ",".join(stalled) + ")")
    elif running:
        question = None
        nxt = "poll gemflow_status; meanwhile collect literature facts"
    elif done and not state.get("analysis"):
        question = None
        nxt = "gemflow_analyze"
    elif not done and not running:
        question = None
        nxt = "gemflow_start (resume from the last completed stage)"
    elif state.get("step") == "curated":
        question = None
        nxt = "gemflow_analyze on the curated model"
    elif state.get("analysis"):
        question = None
        nxt = "gemflow_curate (model vs literature) then gemflow_analyze again"
    else:
        question = None
        nxt = "gemflow_report"

    out = {
        "run_id": run_id,
        "step": ("awaiting_input" if question else
                 ("gapseq_running" if running else state.get("step"))),
        "running": running,
        "pid": pid,
        "wsl_pid": wsl_pid,
        "stages": st,
        "failed_stages": failed,
        "model": str(model) if model.exists() else None,
        "elapsed_s": None,
        "progress": _log_progress(d),
        "stage_log": str(alog) if (alog := _active_log(d)) else "",
        "stage_log_tail": _tail(alog, 12) if alog else "",
        "log_tail": _tail(d / "gapseq.log", lines),
        "next_step": nxt,
    }
    if question:
        out["question"] = question
        out["running"] = False
    if state.get("started_at") and running:
        try:
            t0 = datetime.strptime(state["started_at"], "%Y-%m-%d %H:%M:%S")
            out["elapsed_s"] = int((datetime.now() - t0).total_seconds())
        except Exception:
            pass
    if failed:
        out["failed_log_tail"] = _tail(d / "logs" / f"{failed[0]}.log", 60)
    return out


def watch_run(run_id: str, interval: float = 5.0, iterations: int = 12) -> dict:
    """Repeated status + newest-log tail + file growth, for live demo/GIF.

    Returns one compact tick per iteration plus a final summary.
    """
    d = _run_dir(run_id, create=False)
    ticks = []

    def _count(p):
        try:
            with open(p, "rb") as fh:
                return sum(1 for _ in fh)
        except Exception:
            return 0

    for i in range(max(1, int(iterations))):
        tick: dict = {}
        try:
            st = status_run(run_id, lines=6)
            tick = {
                "t": i + 1,
                "step": st.get("step"),
                "stages": st.get("stages"),
                "elapsed_s": st.get("elapsed_s"),
                "progress": st.get("progress"),
            }
            alog = _active_log(d)
            if alog:
                tick["stage_log"] = str(alog)
                tick["stage_log_lines"] = _count(alog)
                tick["stage_log_tail"] = _tail(alog, 5)
            for pat in ("*find_aligner.log", "*-all-Reactions.tbl",
                        "*-Transporter.tbl", "*-all-Pathways.tbl"):
                for p in sorted(d.glob(pat)):
                    tick.setdefault("files", {})[p.name] = {
                        "lines": _count(p), "bytes": p.stat().st_size}
        except Exception as exc:
            tick = {"t": i + 1, "error": f"{type(exc).__name__}: {exc}"}
        ticks.append(tick)
        if i < int(iterations) - 1:
            time.sleep(max(0.5, float(interval)))
    return {"run_id": run_id, "interval_s": interval, "ticks": ticks,
            "n_ticks": len(ticks)}


def logs_run(run_id: str, lines: int = 100) -> dict:
    d = _run_dir(run_id)
    lines = max(10, min(int(lines), 500))
    chunks = ["===== gapseq.log =====", _tail(d / "gapseq.log", lines)]
    for name in ["find", "find-transport", "draft", "medium", "fill"]:
        p = d / "logs" / f"{name}.log"
        if p.exists():
            chunks += [f"===== {name}.log =====", _tail(p, lines)]
    return {"run_id": run_id, "log": "\n".join(x for x in chunks if x)}


def cancel_run(run_id: str) -> dict:
    state = _load_state(run_id)
    d = _run_dir(run_id)
    pid = state.get("job_pid")
    wsl_pid = state.get("wsl_pid")
    if not _pid_alive(pid) and not _win_pid_alive(wsl_pid):
        return {"run_id": run_id, "status": "not_running", "pid": pid}
    if _pid_alive(pid):
        _wsl_run(f"kill -TERM -{int(pid)} 2>/dev/null || kill -TERM {int(pid)} 2>/dev/null", timeout=15)
        time.sleep(1)
        if _pid_alive(pid):
            _wsl_run(f"kill -KILL -{int(pid)} 2>/dev/null || kill -KILL {int(pid)} 2>/dev/null", timeout=15)
    if IS_WIN and wsl_pid:
        try:
            subprocess.run(["taskkill", "/PID", str(int(wsl_pid)), "/T", "/F"],
                           capture_output=True, text=True, timeout=15)
        except Exception:
            pass
    state["step"] = "cancelled"
    _save_state(run_id, state)
    return {"run_id": run_id, "status": "cancelled", "pid": pid, "wsl_pid": wsl_pid}


# ---------------------------------------------------------------------------
# literature facts
# ---------------------------------------------------------------------------
def save_facts(run_id: str, facts: dict) -> dict:
    state = _load_state(run_id)
    d = _run_dir(run_id)
    path = d / "literature_facts.json"
    current = {}
    if path.exists():
        try:
            current = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            current = {}
    if isinstance(facts, dict):
        current.update(facts)
    current["updated_at"] = _now()
    path.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    state["literature_facts"] = str(path)
    _save_state(run_id, state)
    return {"run_id": run_id, "facts_path": str(path), "keys": sorted(current.keys())}


# ---------------------------------------------------------------------------
# downstream analysis
# ---------------------------------------------------------------------------
def analyze_run(run_id: str, analyses: list[str] | None = None) -> dict:
    from gemflow.core import load, apply_profile, apply_medium_csv
    from gemflow.core import analysis as A
    from gemflow.core.thermo import threshold
    from gemflow.profiles import load_profile

    state = _load_state(run_id)
    cfg = state.get("config", {})
    d = _run_dir(run_id)
    model_path = _local_path(state.get("model_path") or (d / "model.xml"))
    if not model_path.exists():
        raise ValueError(f"model not found yet: {model_path}")

    profile_name = cfg.get("profile") or state.get("profile") or "heterotroph_glucose"
    out = d / "analysis"
    out.mkdir(exist_ok=True)
    wanted = analyses or ["substrate_screen", "auxotrophy_dropone", "fva", "knockout_essential", "thermo"]
    profile = load_profile(profile_name)

    model = load(str(model_path))
    medium_csv = d / "genome-medium.csv"
    medium_from_prediction = (not model_path.name.startswith("model_curated")
                              and medium_csv.exists())
    if medium_from_prediction:
        # Consume gapseq's predicted medium instead of overwriting it with a
        # profile (which may lack O2 and cause a false growth=0).
        apply_medium_csv(model, str(medium_csv))
        summary_medium = str(medium_csv)
    elif not model_path.name.startswith("model_curated"):
        model, bio = apply_profile(model, profile)
        model.objective = bio
        summary_medium = f"profile:{profile_name}"
    else:
        summary_medium = "curated"
    sol = model.optimize()
    if sol.status != "optimal":
        return {"run_id": run_id, "error": "no feasible growth", "status": sol.status}

    summary: dict[str, Any] = {
        "run_id": run_id, "profile": profile_name, "model": str(model_path),
        "medium": summary_medium,
        "growth_rate": round(float(sol.objective_value), 6),
        "files": {},
    }

    if "substrate_screen" in wanted:
        rows = A.substrate_screen(
            model, profile,
            preserve_medium=(model_path.name.startswith("model_curated")
                             or medium_from_prediction))
        p = out / "substrate_screen.tsv"
        p.write_text("substrate\tname\tgrowth\tfeasible\n" + "\n".join(
            f"{r['substrate']}\t{r['name']}\t{r['growth']}\t{r['feasible']}" for r in rows), encoding="utf-8")
        summary["substrate_screen"] = rows
        summary["files"]["substrate_screen"] = str(p)

    if "auxotrophy_dropone" in wanted:
        res = A.auxotrophy_dropone(model)
        p = out / "auxotrophy_dropone.tsv"
        aux_rows = res["rows"]
        p.write_text("nutrient\tname\tcategory\tmu_without\tlevel\tauxotroph\n" + "\n".join(
            f"{r.get('aa') or r.get('cpd')}\t{r.get('name','')}\t{r.get('category','')}\t"
            f"{r.get('mu_without')}\t{r.get('level')}\t{r.get('auxotroph')}" for r in aux_rows), encoding="utf-8")
        summary["auxotrophy"] = {
            "mu_base": res["mu_base"],
            "n_auxotrophic": sum(1 for r in aux_rows if r.get("auxotroph") is True),
            "rows": aux_rows,
        }
        summary["files"]["auxotrophy_dropone"] = str(p)

    if "fva" in wanted:
        rows = A.fva(model, "exchanges")
        p = out / "fva_exchanges.tsv"
        p.write_text("reaction\tname\tmin\tmax\n" + "\n".join(
            f"{r['reaction']}\t{r['name']}\t{r['min']}\t{r['max']}" for r in rows), encoding="utf-8")
        summary["fva_n"] = len(rows)
        summary["files"]["fva_exchanges"] = str(p)

    if "knockout_essential" in wanted:
        ko = A.knockout_essential(model)
        p = out / "knockout_essential.json"
        p.write_text(json.dumps(ko, ensure_ascii=False, indent=2), encoding="utf-8")
        summary["knockout"] = {"growth_rate_wt": ko["growth_rate_wt"],
                               "n_genes_total": ko["n_genes_total"], "n_essential": ko["n_essential"]}
        summary["files"]["knockout_essential"] = str(p)

    if "thermo" in wanted:
        t = profile.get("thermo") or {}
        if t.get("donor") and t.get("acceptor"):
            val = threshold(t["donor"], t["acceptor"])
            summary["thermo"] = {"donor": t["donor"], "acceptor": t["acceptor"],
                                 "threshold": round(float(val), 6)}
            p = out / "thermo.json"
            p.write_text(json.dumps(summary["thermo"], ensure_ascii=False, indent=2), encoding="utf-8")
            summary["files"]["thermo"] = str(p)

    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    state.update({"step": "analyzed", "analysis": summary, "model_path": str(model_path),
                  "next_step": "compare with literature_facts; call gemflow_curate if contradictions"})
    _save_state(run_id, state)
    return summary


# ---------------------------------------------------------------------------
# curation
# ---------------------------------------------------------------------------
def _find_ex(model, cpd: str):
    rid = f"EX_{cpd}_e0"
    if rid in model.reactions:
        return model.reactions.get_by_id(rid)
    for r in model.reactions:
        if r.id.startswith("EX_") and cpd in r.id:
            return r
    return None


def curate_run(run_id: str, operations: list[dict], rationale: str = "",
               evidence: str = "") -> dict:
    import cobra

    state = _load_state(run_id)
    d = _run_dir(run_id)
    model_path = _local_path(state.get("model_path") or (d / "model.xml"))
    if not model_path.exists():
        raise ValueError(f"model not found: {model_path}")
    cfg = state.get("config", {})
    profile_name = cfg.get("profile") or state.get("profile")

    model = cobra.io.read_sbml_model(str(model_path))
    # 保存原模型的培养基交换边界，curate 结束后原样还原，
    # 避免 apply_profile/写盘时把 gapseq 培养基（O2/heme/无机盐等）清空。
    medium_bounds = {
        r.id: (float(r.lower_bound), float(r.upper_bound))
        for r in model.reactions
        if r.id.startswith("EX_") and r.lower_bound < 0
    }
    if profile_name and not model_path.name.startswith("model_curated"):
        try:
            from gemflow.core import apply_profile
            from gemflow.profiles import load_profile
            model, _ = apply_profile(model, load_profile(profile_name))
        except Exception:
            pass

    applied = []
    for op in operations or []:
        kind = (op.get("op") or "").lower()
        if kind in ("seal_exchange", "seal_exchange_cpd"):
            r = _find_ex(model, op["cpd"])
            if r is None:
                raise ValueError(f"exchange not found for {op['cpd']}")
            r.bounds = (0.0, 0.0)
            applied.append({"op": kind, "reaction": r.id, "bounds": [0.0, 0.0]})
        elif kind == "seal_reaction":
            rid = op["reaction"]
            if rid not in model.reactions:
                raise ValueError(f"reaction not found: {rid}")
            model.reactions.get_by_id(rid).bounds = (0.0, 0.0)
            applied.append({"op": kind, "reaction": rid, "bounds": [0.0, 0.0]})
        elif kind == "set_bounds":
            rid = op["reaction"]
            if rid not in model.reactions:
                raise ValueError(f"reaction not found: {rid}")
            lb, ub = float(op["lb"]), float(op["ub"])
            model.reactions.get_by_id(rid).bounds = (lb, ub)
            applied.append({"op": kind, "reaction": rid, "bounds": [lb, ub]})
        elif kind == "set_medium":
            r = _find_ex(model, op["cpd"])
            if r is None:
                raise ValueError(f"exchange not found for {op['cpd']}")
            lb, ub = float(op.get("lb", -10.0)), float(op.get("ub", 0.0))
            r.bounds = (lb, ub)
            applied.append({"op": kind, "reaction": r.id, "bounds": [lb, ub]})
        else:
            raise ValueError(f"unsupported curation op: {kind}")

    n = len(list(d.glob("model_curated_*.xml"))) + 1
    new_model = d / f"model_curated_{n:02d}.xml"
    # 还原培养基（跳过本次显式封死的反应），保证 curate 后模型仍能生长
    sealed = {a["reaction"] for a in applied if a["op"].startswith("seal")}
    for rid, (lb, ub) in medium_bounds.items():
        if rid in sealed:
            continue
        if rid in model.reactions:
            model.reactions.get_by_id(rid).bounds = (lb, ub)
    cobra.io.write_sbml_model(model, str(new_model))

    entry = (
        f"\n## {_now()} — curation #{n}\n"
        f"- rationale: {rationale or '(none)'}\n"
        f"- evidence: {evidence or '(none)'}\n"
        f"- operations: `{json.dumps(applied, ensure_ascii=False)}`\n"
        f"- model: `{new_model.name}`\n"
    )
    with (d / "curation_log.md").open("a", encoding="utf-8") as f:
        f.write(entry)

    state.update({"step": "curated", "model_path": str(new_model),
                  "curation_count": n, "next_step": "gemflow_analyze again on the curated model"})
    _save_state(run_id, state)
    return {"run_id": run_id, "model": str(new_model), "operations": applied,
            "curation_log": str(d / "curation_log.md"), "next_step": "gemflow_analyze"}


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------
def report_run(run_id: str) -> dict:
    state = _load_state(run_id)
    d = _run_dir(run_id)
    facts = {}
    fp = d / "literature_facts.json"
    if fp.exists():
        try:
            facts = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            facts = {}

    lines = [
        f"# gemflow report — {run_id}",
        "",
        f"- genome: `{state.get('genome_input')}`",
        f"- genome id: `{state.get('genome_id')}`",
        f"- domain: {state.get('domain')}",
        f"- profile: {state.get('profile')}",
        f"- step: {state.get('step')}",
        f"- model: `{state.get('model_path') or d / 'model.xml'}`",
        "",
        "## gapseq config",
        "```yaml",
        yaml.safe_dump(state.get("config", {}), sort_keys=False, allow_unicode=True).rstrip(),
        "```",
        "",
        "## analysis summary",
    ]
    ap = d / "analysis" / "summary.json"
    if ap.exists():
        lines += ["```json", ap.read_text(encoding="utf-8").strip(), "```"]
    else:
        lines.append("(not analyzed yet)")

    lines += ["", "## literature facts"]
    lines += ["```json", json.dumps(facts, ensure_ascii=False, indent=2), "```"] if facts else ["(none saved)"]

    cl = d / "curation_log.md"
    lines += ["", "## curation log"]
    lines.append(cl.read_text(encoding="utf-8").strip() if cl.exists() else "(none yet)")

    report = d / "report.md"
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"run_id": run_id, "report": str(report),
            "model": state.get("model_path") or str(d / "model.xml"),
            "analysis_dir": str(d / "analysis"),
            "curation_log": str(cl) if cl.exists() else None}


# ---------------------------------------------------------------------------
# auto mode
# ---------------------------------------------------------------------------
def _auto_watch(run_id: str) -> None:
    """Analyze the model automatically when gapseq finishes (daemon thread)."""
    deadline = time.time() + 3 * 3600
    d = _run_dir(run_id)
    while time.time() < deadline:
        try:
            st = status_run(run_id)
        except Exception:
            return
        if st.get("model"):
            try:
                if st.get("step") not in ("analyzed", "curated"):
                    analyze_run(run_id)
                try:
                    from gemflow.commands import correct as gc
                    diag = gc.diagnose(run_id)
                except Exception as exc:
                    diag = {"error": f"{type(exc).__name__}: {exc}"}
                (d / "auto_summary.json").write_text(
                    json.dumps({"run_id": run_id, "status": st,
                                "diagnosis": diag}, ensure_ascii=False, indent=2),
                    encoding="utf-8")
            except Exception as exc:
                (d / "auto_summary.json").write_text(
                    json.dumps({"run_id": run_id, "error": f"{type(exc).__name__}: {exc}"},
                               ensure_ascii=False, indent=2), encoding="utf-8")
            return
        if not st.get("running"):
            return
        time.sleep(30)


def pipeline_run(genome: str, domain_hint: str = "", profile: str = "",
                 bitscore: int = 200, pathways: str = "all",
                 medium: str = "auto", threads: int = 0,
                 run_id: str = "", auto_promote: bool = False,
                 analyze: bool = True, memote: bool = False,
                 poll: float = 15.0) -> dict:
    """One-line foreground pipeline: init -> configure -> start -> wait -> analyze.

    No questions and no interactive pauses. Use this when the user wants a
    gapseq-style command instead of the step-by-step run/resume workflow.
    """
    init = init_run(genome, domain_hint, run_id)
    rid = init["run_id"]
    domain = domain_hint or init.get("domain") or "auto"
    prof = profile or init.get("suggested_profile") or ""
    configure_run(rid, domain=domain, bitscore=bitscore, pathways=pathways,
                  medium=medium, threads=threads, profile=prof,
                  auto_promote=auto_promote, interactive=False)
    start_run(rid)
    while True:
        st = status_run(rid)
        if st.get("failed_stages"):
            raise RuntimeError(f"gapseq failed: {st['failed_stages']}; see {st.get('log')}")
        if st.get("model") or (st.get("stages") or {}).get("fill") == "done":
            break
        time.sleep(max(1.0, float(poll)))
    result = {"run_id": rid, "model": str(_run_dir(rid) / "model.xml"),
              "status": "done", "stages": status_run(rid).get("stages")}
    if analyze:
        result["analysis"] = analyze_run(rid)
    if memote:
        try:
            from gemflow.commands import memote as gemflow_memote
            result["memote"] = gemflow_memote.run_memote(rid)
        except Exception as exc:
            result["memote_error"] = f"{type(exc).__name__}: {exc}"
    result["report"] = report_run(rid)
    return result


def _fail_msg(run_id: str, st: dict) -> str:
    d = _run_dir(run_id)
    name = st["failed_stages"][0]
    tail = _tail(d / "logs" / f"{name}.log", 20)
    return (f"gapseq failed: {st['failed_stages']}; "
            f"log: {d / 'logs' / (name + '.log')}\n{tail}")


def _wait_pause(run_id: str, expect: str, poll: float, verbose: int) -> dict:
    d = _run_dir(run_id)
    while True:
        st = status_run(run_id)
        if st.get("failed_stages"):
            raise RuntimeError(_fail_msg(run_id, st))
        pause = _read_pause(d)
        if (d / f"stage_{expect}.done").exists() and pause in (expect, ""):
            return st
        if pause and pause != expect:
            # auto-advance through earlier interactive pauses
            continue_run(run_id, {})
            time.sleep(max(1.0, float(poll)))
            continue
        if verbose >= 1:
            print(f"[run] stages={st['stages']} pause={pause!r}", flush=True)
        time.sleep(max(1.0, float(poll)))


def run_one_line(genome: str, domain_hint: str = "", profile: str = "",
                 threads: int = 0, bitscore: int = 200, pathways: str = "all",
                 medium: str = "auto", run_id: str = "", eggnog: bool = False,
                 interpro: bool = False, stop: str = "find",
                 verbose: int = 0, poll: float = 10.0,
                 eggnog_data: str = "", interpro_env: str = "",
                 interpro_apps: str = "", gapseq_verbose: int = 0) -> dict:
    """One-line, non-interactive `run`.

    Runs find (+find-transport) and stops at `--stop` (default find),
    optionally annotating with the official eggNOG / InterProScan CLIs.
    """
    init = init_run(genome, domain_hint, run_id)
    rid = init["run_id"]
    domain = domain_hint or init.get("domain") or "auto"
    if str(domain).lower() not in ("bacteria", "archaea"):
        raise ValueError(
            "domain is required for a one-line run: pass -d Bacteria or "
            "-d Archaea (gapseq needs a concrete domain)")
    domain = str(domain).capitalize()
    prof = profile or init.get("suggested_profile") or ""
    configure_run(rid, domain=domain, bitscore=bitscore, pathways=pathways,
                  medium=medium, threads=threads, profile=prof,
                  interactive=False, gapseq_verbose=gapseq_verbose)
    start_run(rid, skip_question=True)
    # "find" stop point = find + find-transport: all three tables are ready.
    st = _wait_pause(rid, "find-transport", poll, verbose)

    annotations = {}
    if eggnog:
        from gemflow.commands.annotate import run_eggnog
        annotations["eggnog"] = run_eggnog(
            rid, threads=threads, data_dir=eggnog_data, verbose=verbose)
    if interpro:
        from gemflow.commands.annotate import run_interpro
        annotations["interpro"] = run_interpro(
            rid, threads=threads, apps=interpro_apps, verbose=verbose)

    d = _run_dir(rid)
    gid = _load_state(rid).get("genome_id") or Path(init["genome_path"]).stem
    tables = {
        "reactions": str(next((p for p in d.glob("*-all-Reactions.tbl")), "")),
        "pathways": str(next((p for p in d.glob("*-all-Pathways.tbl")), "")),
        "transporters": str(next((p for p in d.glob("*-Transporter.tbl")), "")),
        "orfs": str(next((p for p in d.glob("*-all-ORFs.tbl")), "")),
    }
    out = {
        "run_id": rid,
        "stage": "find",
        "tables": tables,
        "annotations": annotations,
        "stages": st.get("stages"),
    }
    if stop == "find":
        out["status"] = "find_done"
        out["tables_generated"] = tables
        out["next_step"] = (
            f"要修改注释 → gemflow revise {rid} --apply 1  |  "
            f"不修改、直接建模 → gemflow build {rid}"
        )
        return out

    target = {"draft": "draft", "medium": "medium", "fill": "fill"}[stop]
    while True:
        d = _run_dir(rid)
        stt = status_run(rid)
        if stt.get("failed_stages"):
            raise RuntimeError(_fail_msg(rid, stt))
        if (d / f"stage_{target}.done").exists():
            break
        if _read_pause(d):
            continue_run(rid, {})
        elif not stt.get("running"):
            start_run(rid, skip_question=True)
        if verbose >= 1:
            print(f"[run] stages={stt['stages']} pause={_read_pause(d)!r}",
                  flush=True)
        time.sleep(max(1.0, float(poll)))
    out["stage"] = target
    out["stages"] = status_run(rid).get("stages")
    out["status"] = f"{target}_done"
    if target == "fill":
        out["model"] = str(d / "model.xml")
        out["next_step"] = "gemflow analyze / memote / report"
    else:
        out["next_step"] = f"gemflow build {rid} (continue to fill)"
    return out


def build_run(run_id: str, medium: str = "", memote: bool = False,
              analyze: bool = True, poll: float = 10.0,
              verbose: int = 0) -> dict:
    """Continue a run through draft -> medium -> fill, then analyze/report."""
    d = _run_dir(run_id)
    state = _load_state(run_id)
    cfg = dict(state.get("config") or {})
    if medium:
        src = Path(medium).expanduser()
        if not src.exists():
            raise ValueError(f"medium not found: {src}")
        dst = d / "medium.csv"
        shutil.copyfile(src, dst)
        cfg["medium"] = _wsl_path(dst)
        cfg_path = d / "gapseq_config.yaml"
        cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False,
                                           allow_unicode=True), encoding="utf-8")
        state["config"] = cfg
        state["config_path"] = str(cfg_path)
        _save_state(run_id, state)

    auto_analyzed = False
    while True:
        st = status_run(run_id)
        if st.get("failed_stages"):
            raise RuntimeError(_fail_msg(run_id, st))
        if (d / "stage_fill.done").exists() and (d / "model.xml").exists():
            break
        pause = _read_pause(d)
        if pause:
            if pause == "fill":
                # continue_run(fill) runs the analyze stage itself
                continue_run(run_id, {})
                auto_analyzed = True
                break
            continue_run(run_id, {})
        elif not st.get("running"):
            start_run(run_id, skip_question=True)
        if verbose >= 1:
            print(f"[build] stages={st['stages']} pause={_read_pause(d)!r}",
                  flush=True)
        time.sleep(max(1.0, float(poll)))

    result = {"run_id": run_id, "model": str(d / "model.xml"),
              "stages": status_run(run_id).get("stages")}
    if analyze and not auto_analyzed:
        result["analysis"] = analyze_run(run_id)
    if memote:
        try:
            from gemflow.commands import memote as gemflow_memote
            result["memote"] = gemflow_memote.run_memote(run_id)
        except Exception as exc:
            result["memote_error"] = f"{type(exc).__name__}: {exc}"
    result["report"] = report_run(run_id)
    return result


def all_run(genome: str, domain_hint: str = "", profile: str = "",
            threads: int = 0, bitscore: int = 200, pathways: str = "all",
            medium: str = "auto", run_id: str = "", eggnog: bool = False,
            interpro: bool = False, revise: bool = False, memote: bool = False,
            community_config: str = "", verbose: int = 0,
            poll: float = 10.0, eggnog_data: str = "",
            interpro_env: str = "", interpro_apps: str = "",
            gapseq_verbose: int = 0) -> dict:
    """Full-auto chain: find -> annotate -> revise(auto) -> build -> analyze."""
    r = run_one_line(genome, domain_hint, profile, threads, bitscore, pathways,
                     medium, run_id, eggnog, interpro, "find", verbose, poll,
                     eggnog_data, interpro_env, interpro_apps, gapseq_verbose)
    rid = r["run_id"]
    if revise:
        from gemflow.commands.revise import revise
        r["revise"] = revise(rid, apply=1)
    r["build"] = build_run(rid, medium=medium if medium and medium != "auto"
                           else "", memote=memote, analyze=True, poll=poll,
                           verbose=verbose)
    if community_config:
        from gemflow.commands import community as comm
        r["community"] = comm.simulate_config(community_config)
    return r


def auto_run(genome: str, domain_hint: str = "", profile: str = "",
             bitscore: int = 200, pathways: str = "all", medium: str = "auto",
             threads: int = 16, auto_promote: bool = False,
             auto_analyze: bool = True) -> dict:
    """One-call mode: init -> configure defaults -> start -> auto analyze.

    No questions. The watcher thread runs analyze + diagnose when model.xml
    appears, writing auto_summary.json. auto_promote=True lets the pre-draft
    hook promote table rows that already have high-confidence annotations.tsv
    evidence; default is False.
    """
    init = init_run(genome, domain_hint)
    run_id = init["run_id"]
    domain = init.get("domain") or "auto"
    prof = profile or init.get("profile_suggestion") or ""
    cfg = configure_run(run_id, domain=domain, bitscore=bitscore,
                        pathways=pathways, medium=medium, threads=threads,
                        profile=prof, auto_promote=auto_promote)
    started = start_run(run_id)
    if auto_analyze:
        threading.Thread(target=_auto_watch, args=(run_id,), daemon=True).start()
    return {
        "run_id": run_id,
        "status": "started",
        "config": cfg,
        "start": started,
        "auto_analyze": auto_analyze,
        "auto_promote": auto_promote,
        "next_step": "gapseq runs in background; auto_summary.json appears after fill + analyze",
    }


# ---------------------------------------------------------------------------
# guide
# ---------------------------------------------------------------------------
def guide() -> dict:
    return {
        "workflow": [
            "gemflow_init(genome, domain_hint) -> returns run_id + questions",
            "ask the user the returned questions (domain/profile/bitscore/pathways/medium/threads)",
            "gemflow_configure(run_id, ...) -> writes gapseq_config.yaml",
            "gemflow_start(run_id) -> returns immediately; gapseq runs detached in WSL",
            "while running: read literature (web_search/gtdb/bacdive/interpro/eggnog) and gemflow_save_facts",
            "gemflow_status / gemflow_logs -> poll until model.xml exists",
            "gemflow_analyze(run_id) -> substrate_screen/auxotrophy/FVA/knockout/thermo TSVs",
            "gemflow_diagnose(run_id) -> R1-R4 contradiction candidates",
            "gemflow_save_annotations / gemflow_import_eggnog / gemflow_import_interpro -> evidence table",
            "gemflow_apply_rule(run_id, rule, target, evidence, action, params) -> deterministic edit/rebuild",
            "gemflow_analyze again; repeat until model matches literature",
            "gemflow_report(run_id) -> report.md",
        ],
        "rules": "Use the gemflow skill's correction rules as hard constraints; "
                 "never fabricate numbers; every curation needs a literature/probe citation.",
        "background": "gapseq is launched as a detached Windows wsl.exe process "
                      "(DETACHED_PROCESS), which keeps the WSL VM alive and survives the "
                      "chat turn. Use gemflow_status to poll and gemflow_cancel to stop.",
    }
