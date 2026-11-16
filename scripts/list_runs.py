#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""List gemflow runs and whether eggNOG output already exists."""
from __future__ import annotations

import os
from pathlib import Path

import yaml

ROOT = Path(os.environ.get("GEMFLOW_RUNS", str(Path.home() / "gemflow-runs")))
print("RUN\tDOMAIN\tPROFILE\tINPUT\tEGGNOG")
for d in sorted(p for p in ROOT.glob("*") if p.is_dir()):
    cfg_path = d / "gapseq_config.yaml"
    cfg = {}
    if cfg_path.exists():
        try:
            cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        except Exception:
            cfg = {}
    faa = next((d / n for n in ("genome.faa", "annotation_input.faa")
                if (d / n).exists()), None)
    fna = d / "genome.fna"
    src = faa or (fna if fna.exists() else None)
    egg = d / "eggnog" / "annotation.emapper.annotations"
    print("\t".join([
        d.name,
        str(cfg.get("domain") or ""),
        str(cfg.get("profile") or ""),
        str(src.name) if src else "MISSING",
        "yes" if egg.exists() else "no",
    ]))
