#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow revise: annotation-driven pre-draft correction.

`revise` runs the pre-draft comparison between annotations.tsv and
all-Reactions.tbl, then either reports candidates (--apply 0, default) or
promotes them (--apply 1). Scope is restricted by --rxns / --rxn-file when
given; otherwise every evidence-supported correction is applied.
"""
from __future__ import annotations

import time
from pathlib import Path

from gemflow.core import workflow as w
from gemflow.commands.pre_draft import run as pre_draft_run


def _parse_rxn_file(path: str) -> set[str]:
    out = set()
    for line in Path(path).expanduser().read_text(encoding="utf-8-sig",
                                                  errors="replace").splitlines():
        line = line.strip().lstrip("\ufeff")
        if not line or line.startswith("#"):
            continue
        out.add(line.split()[0].split("\t")[0].strip())
    return out


def revise(run_id: str, rxns: list[str] | None = None, rxn_file: str = "",
           apply_level: int = 0, evalue: float = 1e-10, pident: float = 30.0,
           qcov: float = 75.0, scov: float = 70.0,
           threshold: float = 200.0) -> dict:
    d = w._run_dir(run_id)
    if not list(d.glob("*-all-Reactions.tbl")):
        raise ValueError(
            "no all-Reactions.tbl; run `gemflow run ... --stop find` first")
    if not (d / "annotations.tsv").exists():
        raise ValueError(
            "no annotations.tsv; use `gemflow run ... -e/-i` or import manually")

    only = set(rxns or [])
    if rxn_file:
        only |= _parse_rxn_file(rxn_file)
    auto = 1 if apply_level >= 1 else 0

    res = pre_draft_run(
        d, auto_promote=auto, threshold=threshold,
        only_rxns=only or None, max_evalue=evalue, min_pident=pident,
        min_qcov=qcov, min_scov=scov)

    out = {
        "run_id": run_id,
        "apply": apply_level,
        "scope": sorted(only) if only else "all",
        "parameters": {"evalue": evalue, "pident": pident, "qcov": qcov,
                       "scov": scov, "threshold": threshold},
        "pre_draft": res,
        "report": str(d / "pre_draft_report.md"),
    }

    if auto and res.get("promoted"):
        # Clean any stale draft/fill markers, then run the official
        # `gapseq draft` via the staged runner (pauses at draft).
        from gemflow.commands.correct import reset_from_stage
        reset_from_stage(run_id, "draft")
        w.start_run(run_id, skip_question=True)
        while True:
            st = w.status_run(run_id)
            if st.get("failed_stages"):
                raise RuntimeError(f"draft failed: {st['failed_stages']}")
            if (d / "stage_draft.done").exists():
                break
            time.sleep(max(1.0, 5.0))
        drafts = sorted(d.glob("*-draft.RDS"))
        out["draft_model"] = str(drafts[-1]) if drafts else None
        out["status"] = "revised_and_drafted"
        out["next_step"] = f"gemflow build {run_id}"
    else:
        out["status"] = "report_only" if apply_level == 0 else "no_changes"
        out["next_step"] = (f"gemflow revise {run_id} --apply 1" if not auto
                            else f"gemflow build {run_id}")
    return out
