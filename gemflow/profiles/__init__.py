#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""profiles — 菌种知识 = 数据（YAML），不是代码。

一个 profile 描述「某类菌」的培养基 / 电子供受体 / 预期表型 / 该封的伪反应。
核心代码只读 profile，不认具体菌种。新增菌种 = 新增一个 YAML，不改代码。
"""
import os

from ._profile import Profile, load_profile, list_profiles, PROFILES_DIR

__all__ = ["Profile", "load_profile", "list_profiles", "PROFILES_DIR"]
