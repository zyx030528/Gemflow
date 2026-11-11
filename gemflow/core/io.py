#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""io.py — 模型读写工具，菌种无关。

坑：libsbml 读不了非 ASCII（中文）路径 → 先复制到 ASCII 临时文件再读。
"""
import os
import shutil
import tempfile

import cobra


def load(path):
    """读 SBML。中文路径自动绕行到 ASCII 临时文件（libsbml 限制）。"""
    if any(ord(c) > 127 for c in path):
        tmp = os.path.join(tempfile.gettempdir(), "gemflow_%d.xml" % os.getpid())
        shutil.copyfile(path, tmp)
        return cobra.io.read_sbml_model(tmp)
    return cobra.io.read_sbml_model(path)


def find_ex(model, cpd):
    """按 ModelSEED 化合物 ID 找其胞外交换反应 EX_{cpd}_e0。找不到返回 None。"""
    rid = "EX_%s_e0" % cpd
    return model.reactions.get_by_id(rid) if rid in model.reactions else None
