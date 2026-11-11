#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""identify.py — 组合 taxonomy + lifestyle，输出「识别结论 + 建议 profile」。"""
from .taxonomy import classify_domain
from .lifestyle import infer_lifestyle, suggest_profile


def identify_organism(genome_fna="", annotation_table="", domain_hint="",
                      gtdbtk_bin="gtdbtk", out_dir="", prefix="gemflow"):
    """一步识别：域 → 生活型 → 建议 profile。

    输入任一：
      genome_fna       基因组（给 GTDB-Tk 分类）
      annotation_table Stage 2 合并注释表（给标记通路扫描）
      domain_hint      显式给 "archaea"/"bacteria"（最快）
    返回 {domain, method, lineage, lifestyle_hits, markers_found,
          suggested_profile, caveats}。
    """
    tax = classify_domain(genome_fna, domain_hint, gtdbtk_bin, out_dir, prefix)
    domain = tax["domain"]
    life = infer_lifestyle(annotation_table, domain)
    prof = suggest_profile(domain, life["lifestyle_hits"])

    caveats = []
    if domain is None:
        caveats.append("domain 未确定：给 domain_hint 或跑 GTDB-Tk")
    if not life["markers_found"]:
        caveats.append("注释表里没扫到任何标记通路：生活型需 agent 读文献补充")
    if prof is None:
        caveats.append("无直接匹配的 profile：请 agent 调研该菌文献后新建/选择")

    return {
        "domain": domain,
        "method": tax["method"],
        "lineage": tax["lineage"],
        "lifestyle_hits": life["lifestyle_hits"],
        "markers_found": life["markers_found"],
        "n_kos_annotated": life["n_kos_annotated"],
        "suggested_profile": prof,
        "caveats": caveats,
    }
