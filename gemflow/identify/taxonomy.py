#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""taxonomy.py — 域 + 分类识别（确定性）。

首选 GTDB-Tk（`gtdbtk classify_wf`），太重时用显式 domain_hint 或
16S/k-mer 近似。这里做薄封装，不硬依赖 GTDB-Tk 是否安装。
"""
import os
import subprocess


def classify_domain(genome_fna="", domain_hint="", gtdbtk_bin="gtdbtk",
                    out_dir="", prefix="gemflow", timeout=3600):
    """返回 {domain, method, lineage, note}。

    - 若给 domain_hint（"archaea"/"bacteria"）则直接采用。
    - 否则若 GTDB-Tk 可用则跑 classify_wf 解析结果。
    - 都不可用则 domain=None，由 lifestyle 推断或 agent 补。
    """
    hint = (domain_hint or "").strip().lower()
    if hint in ("archaea", "ar"):
        return {"domain": "archaea", "method": "domain_hint",
                "lineage": None, "note": "user-provided domain hint"}
    if hint in ("bacteria", "ba"):
        return {"domain": "bacteria", "method": "domain_hint",
                "lineage": None, "note": "user-provided domain hint"}

    if not genome_fna or not os.path.exists(genome_fna):
        return {"domain": None, "method": "none",
                "lineage": None,
                "note": "no genome + no domain hint; run GTDB-Tk or set domain_hint"}

    out = out_dir or os.path.join(os.path.dirname(genome_fna), "gtdbtk_out")
    summary = os.path.join(out, prefix + ".summary.tsv")
    if not os.path.exists(summary):
        try:
            subprocess.run(
                [gtdbtk_bin, "classify_wf", "-x", "fna",
                 "--genome_dir", os.path.dirname(genome_fna),
                 "--out_dir", out, "--prefix", prefix, "--cpus", "4"],
                check=False, timeout=timeout,
                capture_output=True, text=True,
            )
        except Exception as e:  # pragma: no cover
            return {"domain": None, "method": "gtdbtk_error",
                    "lineage": None, "note": str(e)}

    if os.path.exists(summary):
        with open(summary, "r", encoding="utf-8") as f:
            header = f.readline().rstrip("\n").split("\t")
            line = f.readline().rstrip("\n").split("\t")
        if len(line) > 1:
            lineage = dict(zip(header, line)).get("classification")
            domain = "archaea" if "d__Archaea" in (lineage or "") else "bacteria"
            return {"domain": domain, "method": "gtdbtk",
                    "lineage": lineage, "note": ""}
    return {"domain": None, "method": "gtdbtk_no_result",
            "lineage": None, "note": "GTDB-Tk produced no summary; set domain_hint"}
