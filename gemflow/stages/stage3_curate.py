#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 3 — 校正（模型 vs 证据 闭环）+ curation log。

这是决定模型好坏、也最该由 agent 承担的一步。核心资产是 curation log：
每次修正都记「改了什么、依据哪条文献/哪个探针」，这是发表的硬通货。
"""
import json
import os
import time


def new_log_entry(action, target, before, after, evidence, source=""):
    """一条 curation 记录。action: seal_reaction | open_bounds | add_pathway | ...
    evidence 填「依据哪条文献（表号/段落）或哪个探针结果」。"""
    return {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "action": action,
        "target": target,
        "before": before,
        "after": after,
        "evidence": evidence,
        "source": source,
    }


def append_log(log_path, entry):
    """追加一条记录到 JSONL 日志。"""
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def apply_curation(model, entries):
    """把 curation 记录应用到模型（seal_reaction / set_bounds）。"""
    for e in entries:
        if e["action"] == "seal_reaction":
            if e["target"] in model.reactions:
                model.reactions.get_by_id(e["target"]).bounds = (0.0, 0.0)
        elif e["action"] == "set_bounds":
            rxn, lb, ub = e["target"], e["after"][0], e["after"][1]
            if rxn in model.reactions:
                model.reactions.get_by_id(rxn).bounds = (lb, ub)
    return model


def load_log(log_path):
    """读回 JSONL 日志 → list[dict]。"""
    if not os.path.exists(log_path):
        return []
    out = []
    with open(log_path, "r", encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if ln:
                out.append(json.loads(ln))
    return out
