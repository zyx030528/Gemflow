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

from gemflow.core import workflow as w


def _model_path(run_id: str, override: str = "") -> Path:
    d = w._run_dir(run_id)
    if override:
        return Path(override).expanduser()
    curated = sorted(d.glob("model_curated_*.xml"))
    return curated[-1] if curated else d / "model.xml"


def _summarize(res) -> dict:
    """Reduce memote's nested result to a terminal-friendly summary."""
    tests = {}
    if isinstance(res, dict):
        candidate = res.get("tests")
        if isinstance(candidate, dict):
            tests = candidate
        else:
            tests = {k: v for k, v in res.items() if str(k).startswith("test_")}
    elif hasattr(res, "tests"):
        tests = res.tests

    summary = {"passed": 0, "failed": 0, "skipped": 0, "errored": 0, "other": 0}
    failed = []
    for name, item in tests.items():
        status = None
        metric = None
        message = ""
        title = name
        if isinstance(item, dict):
            title = item.get("title") or name
            metric = item.get("metric")
            message = str(item.get("message") or "")
            raw = item.get("result")
            if isinstance(raw, dict):
                vals = [str(v).lower() for v in raw.values()]
                status = ("failed" if "failed" in vals else
                          "errored" if "errored" in vals else
                          "skipped" if "skipped" in vals else
                          "passed" if "passed" in vals else "other")
            else:
                status = str(raw or "other").lower()
        else:
            status = str(item).lower()
        status = status if status in summary else "other"
        summary[status] += 1
        if status == "failed":
            failed.append({
                "name": name, "title": title, "metric": metric,
                "message": message[:220],
            })
    return {"counts": summary, "failed_tests": failed,
            "n_tests": sum(summary.values())}


def run_memote(run_id: str, model_path: str = "", timeout: int = 900) -> dict:
    path = _model_path(run_id, model_path)
    if not path.exists():
        raise ValueError(f"model not found: {path}")
    outdir = w._run_dir(run_id) / "analysis"
    outdir.mkdir(parents=True, exist_ok=True)
    html = outdir / "memote.html"
    result_json = outdir / "memote.json"
    raw_json = outdir / "memote_raw.json"
    log = outdir / "memote.log"

    result = {
        "run_id": run_id,
        "model": str(path),
        "html": str(html),
        "json": str(result_json),
        "raw_json": str(raw_json),
        "score": None,
        "returncode": None,
        "method": "",
        "error": "",
        "summary": None,
        "failed_tests": [],
    }

    raw = None
    # Prefer the official Python API when installed.
    try:
        from memote.suite.api import test_model, validate_model
        model, sbml_version, notifications = validate_model(str(path))
        code, raw = test_model(model, sbml_version=sbml_version, results=True)
        result["returncode"] = code
        result["method"] = "memote.suite.api.test_model"
        result["notifications"] = notifications
        summary = _summarize(raw)
        result["summary"] = summary["counts"]
        result["failed_tests"] = summary["failed_tests"]
        # test_model() does not compute the weighted score; the report class does.
        try:
            from memote.suite.reporting import ReportConfiguration, SnapshotReport
            report = SnapshotReport(
                result=raw, configuration=ReportConfiguration.load())
            report.compute_score()
            result["score"] = float(raw["score"]["total_score"])
        except Exception:
            score = getattr(raw, "total_score", None)
            if score is None and isinstance(raw, dict):
                score = raw.get("total_score")
            if score is None and isinstance(raw, dict):
                score = (raw.get("score") or {}).get("total_score") \
                    if isinstance(raw.get("score"), dict) else None
            result["score"] = float(score) if score is not None else None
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

    if raw is not None:
        raw_json.write_text(json.dumps(raw, ensure_ascii=False, indent=2,
                                       default=str), encoding="utf-8")
    result_json.write_text(json.dumps(result, ensure_ascii=False, indent=2,
                                      default=str), encoding="utf-8")
    result["log"] = str(log)
    return result
