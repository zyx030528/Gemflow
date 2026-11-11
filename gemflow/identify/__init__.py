#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""identify — 从序列/注释识别「它是什么菌」，再对应到下游 profile。

分两层（诚实边界）：
  1. 域（古菌/细菌）+ 分类      —— 确定性，GTDB-Tk / 16S（taxonomy.py）
  2. 代谢生活型（吃什么/电子受体）—— 半自动，扫标记通路（lifestyle.py），
     精确到「缺哪个 AA、该封哪条反应」仍需 agent 读文献补。
"""
from .taxonomy import classify_domain
from .lifestyle import infer_lifestyle, suggest_profile, MARKERS
from .identify import identify_organism

__all__ = ["classify_domain", "infer_lifestyle", "suggest_profile", "MARKERS",
           "identify_organism"]
