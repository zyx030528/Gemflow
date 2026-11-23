#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Security roots and the structured error envelope for gemflow MCP.

Design notes (inspired by, not copied from, FigTreeKit-MCP):
- one writable root (runs) + read-only roots (data + --allow-read-root);
- inputs are resolved with Path.resolve() and must stay inside the roots;
- paths containing '..' components are rejected before resolution;
- every tool answer is wrapped in {ok, data|code|error_key|error|...}.
"""
from __future__ import annotations

import functools
import json
import os
import shlex
from pathlib import Path

DEFAULT_CONTENT_MAX_BYTES = 10 * 1024 * 1024  # 10 MiB


class GFlowError(Exception):
    """Structured tool error with a stable machine-readable code."""

    def __init__(self, code: str, message: str, key: str = "",
                 detail: str = "", run_dir: str | None = None):
        super().__init__(message)
        self.code = code
        self.key = key or code.lower().replace("_", ".")
        self.detail = detail
        self.run_dir = run_dir


def _roots_from_env() -> tuple[Path, Path, list[Path]]:
    runs = Path(os.environ.get("GEMFLOW_RUNS") or Path.home() / "gemflow-runs")
    data = Path(os.environ.get("GEMFLOW_DATA") or Path.home() / "gemflow-data")
    extras = []
    raw = os.environ.get("GEMFLOW_MCP_READ_ROOTS", "")
    if raw:
        extras = [Path(p) for p in raw.split(";") if p.strip()]
    return runs.resolve(), data.resolve(), [p.resolve() for p in extras]


class Roots:
    """Path whitelist used by all tools that accept filesystem paths."""

    def __init__(self, runs_root: Path, data_root: Path, read_roots: list[Path],
                 content_max_bytes: int = DEFAULT_CONTENT_MAX_BYTES):
        self.runs = runs_root
        self.data = data_root
        self.read = [runs_root, data_root] + list(read_roots)
        self.content_max_bytes = int(content_max_bytes)

    @classmethod
    def from_env(cls) -> "Roots":
        runs, data, extras = _roots_from_env()
        maxb = int(os.environ.get("GEMFLOW_MCP_CONTENT_MAX_BYTES",
                                  DEFAULT_CONTENT_MAX_BYTES))
        return cls(runs, data, extras, maxb)

    def _inside(self, path: Path) -> bool:
        try:
            path.relative_to(self.runs)
            return True
        except ValueError:
            pass
        for root in self.read:
            try:
                path.relative_to(root)
                return True
            except ValueError:
                pass
        return False

    def check_input(self, path: str | Path, what: str = "path") -> Path:
        s = str(path)
        if ".." in Path(s).parts:
            raise GFlowError(
                "PATH_REJECTED", f"{what} contains '..' components",
                "security.path", f"path={s}")
        p = Path(s).expanduser().resolve()
        if not p.exists():
            raise GFlowError("PATH_NOT_FOUND", f"{what} not found: {p}",
                             "io.not_found", f"path={p}")
        if not self._inside(p):
            raise GFlowError(
                "PATH_OUTSIDE_ROOTS",
                f"{what} is outside the allowed roots "
                f"(runs={self.runs}, data={self.data}, extra roots)",
                "security.path", f"path={p}")
        if p.is_file() and p.stat().st_size > self.content_max_bytes:
            raise GFlowError(
                "PATH_TOO_LARGE",
                f"{what} exceeds the content limit "
                f"({self.content_max_bytes} bytes)",
                "security.size", f"path={p} size={p.stat().st_size}")
        return p

    def check_run_dir(self, run_id: str) -> Path:
        d = self.runs / run_id
        d.mkdir(parents=True, exist_ok=True)
        return d


def envelope(fn):
    """Wrap a tool so every answer is {ok: true, data: ...} or a structured
    error {ok: false, code, error_key, error, error_detail, run_dir}."""

    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            data = fn(*args, **kwargs)
            return {"ok": True, "data": json.loads(
                json.dumps(data, ensure_ascii=False, default=str))}
        except GFlowError as exc:
            return {"ok": False, "code": exc.code, "error_key": exc.key,
                    "error": str(exc), "error_detail": exc.detail,
                    "details": None, "run_dir": exc.run_dir}
        except Exception as exc:  # noqa: BLE001 - last line of defence
            return {"ok": False, "code": "INTERNAL_ERROR",
                    "error_key": "internal", "error": f"{type(exc).__name__}: {exc}",
                    "error_detail": None, "details": None, "run_dir": None}

    return wrapped


# ---------------------------------------------------------------------------
# Reproducibility: MCP tools echo the equivalent gemflow CLI recipe.
# ---------------------------------------------------------------------------

def echo(data: dict, cli_command: str, config_json: dict | None = None) -> dict:
    """Attach the reproducible CLI recipe to a mutating tool's result."""
    if isinstance(data, dict):
        data["cli_command"] = cli_command
        data["config_json"] = config_json
        data["reproducible"] = True
    return data


def cli_run(genome, domain_hint, profile, threads, bitscore, medium,
            run_id, eggnog, interpro, stop) -> str:
    parts = ["gemflow", "run", str(genome)]
    if domain_hint:
        parts += ["-d", str(domain_hint)]
    if profile:
        parts += ["-p", str(profile)]
    if threads:
        parts += ["-t", str(threads)]
    if int(bitscore) != 200:
        parts += ["-b", str(bitscore)]
    if eggnog:
        parts.append("-e")
    if interpro:
        parts.append("-i")
    if medium and str(medium) != "auto":
        parts += ["--medium", str(medium)]
    if stop != "find":
        parts += ["--stop", str(stop)]
    if run_id:
        parts += ["--run-id", str(run_id)]
    return shlex.join(parts)


def cli_revise(run_id, rxns, rxn_file, apply, evalue, pident, qcov, scov,
               threshold) -> str:
    parts = ["gemflow", "revise", str(run_id)]
    if rxns:
        parts += ["--rxns", ",".join(rxns)]
    if rxn_file:
        parts += ["--rxn-file", str(rxn_file)]
    parts += ["--apply", str(apply)]
    if float(evalue) != 1e-10:
        parts += ["--evalue", repr(float(evalue))]
    if float(pident) != 30.0:
        parts += ["--pident", str(pident)]
    if float(qcov) != 75.0:
        parts += ["--qcov", str(qcov)]
    if float(scov) != 70.0:
        parts += ["--scov", str(scov)]
    if float(threshold) != 200.0:
        parts += ["--threshold", str(threshold)]
    return shlex.join(parts)


def cli_build(run_id, medium, memote, analyze) -> str:
    parts = ["gemflow", "build", str(run_id)]
    if medium:
        parts += ["--medium", str(medium)]
    if memote:
        parts.append("--memote")
    if not analyze:
        parts.append("--no-analyze")
    return shlex.join(parts)


def cli_all(genome, domain_hint, profile, threads, bitscore, medium,
            run_id, eggnog, interpro, revise, memote, community) -> str:
    parts = ["gemflow", "all", str(genome)]
    if domain_hint:
        parts += ["-d", str(domain_hint)]
    if profile:
        parts += ["-p", str(profile)]
    if threads:
        parts += ["-t", str(threads)]
    if int(bitscore) != 200:
        parts += ["-b", str(bitscore)]
    if eggnog:
        parts.append("-e")
    if interpro:
        parts.append("-i")
    if medium and str(medium) != "auto":
        parts += ["--medium", str(medium)]
    if revise:
        parts.append("--revise")
    if memote:
        parts.append("--memote")
    if community:
        parts += ["--community", str(community)]
    if run_id:
        parts += ["--run-id", str(run_id)]
    return shlex.join(parts)
