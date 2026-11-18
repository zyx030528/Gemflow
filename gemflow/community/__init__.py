#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow.community — 多菌共生 / 群落模拟。

把 N 个单菌模型合并成一个「共享胞外腔室（lumen）」的群落模型，
交叉喂养自动出现：A 菌往 lumen 排的代谢物能被 B 菌从 lumen 摄取
（本项目 SC1:MC3 的 H2 平衡就是这一机制的实例）。
"""
from .community import (
    LUMEN, prefix_species, build_community, add_lumen_medium,
    set_objective, growth, crossfeed,
)
from .ratio import tradeoff, ratio_range, ratio_sweep
from .dfba import dfba
from . import micom_backend

__all__ = [
    "LUMEN", "prefix_species", "build_community", "add_lumen_medium",
    "set_objective", "growth", "crossfeed",
    "tradeoff", "ratio_sweep", "ratio_range", "dfba", "micom_backend",
]
