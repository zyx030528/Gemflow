#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Run MEMOTE on a gemflow model and store JSON + HTML.

This is a thin wrapper around the official MEMOTE test suite; it does not
reimplement any quality checks.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import cobra

import gemflow_workflow as w


def _model_path(run_id: str, override: str = "") -> Path:
    d = w._run_dir(run_id)
    if override:
        return Path(override).expanduser()
    curated = sorted(d.glob("model_curated_*.xml"))
    return curated[-1] if curated else d / "model.xml"


def run_memote(run_id: str, model_path: str = "", timeout: int = 900) -> dict:
    path = _model_path(run_id, model_path)
    if not path.exists():
        raise ValueError(f"model not found: {path}")
    outdir = w._run_dir(run_id) / "analysis"
    outdir.mkdir(parents=True, exist_ok=True)
    html = outdir / "memote.html"
    result_json = outdir / "memote.json"
    log = outdir / "memote.log"

    result = {
        "run_id": run_id,
        "model": str(path),
        "html": str(html),
        "json": str(result_json),
        "score": None,
        "returncode": None,
        "method": "",
        "error": "",
    }

    # Prefer the official Python API when installed.
    try:
        from memote.suite.api import test_model
        model = cobra.io.read_sbml_model(str(path))
        code, res = test_model(model, results=True)
        result["returncode"] = code
        result["method"] = "memote.suite.api.test_model"
        # The API result is nested; keep the full object for provenance.
        try:
            result["result"] = res
            score = getattr(res, "total_score", None)
            if score is None and isinstance(res, dict):
                score = res.get("total_score") or res.get("score")
            if score is None:
                score = getattr(res, "score", None)
            result["score"] = float(score) if score is not None else None
        except Exception:
            pass
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"

    # CLI is the fallback for HTML and also gives a human-readable log.
    exe = shutil.which("memote")
    if exe:
        cmd = [exe, "report", "snapshot", "--filename", str(html), str(path)]
        try:
            proc = subprocess.run(cmd, text=True, capture_output=True,
                                  timeout=timeout)
            result["returncode"] = proc.returncode if result["returncode"] is None else result["returncode"]
            result["method"] = result["method"] or "memote CLI"
            log.write_text((proc.stdout or "") + "\n" + (proc.stderr or ""),
                           encoding="utf-8")
            if proc.returncode != 0 and not result["error"]:
                result["error"] = (proc.stderr or proc.stdout or "")[-1000:]
        except Exception as exc:
            result["error"] = result["error"] or f"{type(exc).__name__}: {exc}"
    elif not result["error"]:
        result["error"] = "memote not installed (pip install memote)"

    result_json.write_text(json.dumps(result, ensure_ascii=False, indent=2,
                                      default=str), encoding="utf-8")
    result["log"] = str(log)
    return result
