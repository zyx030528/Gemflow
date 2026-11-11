#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow — 通用（菌种无关）的基因组尺度代谢模型重建/校正/分析框架。

分层：
  gemflow.core       通用核心（只认 SBML + profile，不认菌种）
  gemflow.profiles   菌种知识 = 数据（YAML），不是代码
  gemflow.identify   从序列/注释识别域 + 代谢生活型 → 建议 profile
  gemflow.stages     六阶段流水线入口（gapseq → 注释 → 校正 → 分析 → 报告）

设计原则：任何"某个菌才这样"的知识都放进 profile 或由 agent 调研补上，
核心代码里绝不硬编码某一种菌。
"""

__version__ = "0.2.0"
