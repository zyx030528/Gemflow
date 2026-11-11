#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lifestyle.py — 代谢生活型推断（半自动）。

扫注释表里的标记 KEGG 直系同源基因（KO），判断该菌有哪种「特殊能量代谢」，
再映射到建议 profile。精确到菌株特异表型（缺哪个 AA 等）仍需 agent 读文献。

注释表格式（TSV，来自 Stage 2 合并注释）：
  gene_id<TAB>KO<TAB>...（KO 列可含逗号分隔的多个 KO）
"""
import os

# 标记通路 → KO 集合（KEGG ortholog，均已核对为常用标准 ID）
MARKERS = {
    "methanogenesis": {
        "ko": {"K00399"},          # mcrA 甲基辅酶 M 还原酶 α 亚基（产甲烷独有）
        "desc": "产甲烷（甲基辅酶 M 还原酶）",
    },
    "sulfate_reduction": {
        "ko": {"K11180", "K11181"},  # dsrA/dsrB 异化亚硫酸盐还原酶
        "desc": "硫酸盐还原",
    },
    "carbon_fixation": {
        "ko": {"K01601"},          # rbcL RubisCO（自养/卡尔文循环）
        "desc": "碳固定（自养）",
    },
    "nitrogen_fixation": {
        "ko": {"K02588"},          # nifH 固氮酶铁蛋白
        "desc": "固氮",
    },
    "photosynthesis": {
        "ko": {"K02689", "K02703"},  # psaA / psbA
        "desc": "光合作用",
    },
    "aerobic_respiration": {
        "ko": {"K02274"},          # coxA 细胞色素 c 氧化酶亚基 I
        "desc": "好氧呼吸（细胞色素 c 氧化酶）",
    },
}

# 域 × 生活型 → 建议 profile（heuristic，agent 可覆盖）
_PROFILE_MAP = [
    (("archaea", "methanogenesis"), "methanogen_h2"),
    (("archaea", "carbon_fixation"), None),   # 古菌自养需进一步区分，交给 agent
    (("archaea", None), "peptide_fermenter"),  # 古菌且无产甲烷/自养 → 先按肽发酵试
    (("bacteria", "sulfate_reduction"), None),
    (("bacteria", "carbon_fixation"), None),
    (("bacteria", None), "heterotroph_glucose"),  # 细菌默认 → 葡萄糖异养
]


def _read_kos(annotation_table):
    """解析注释表 → {ko: [gene_id, ...]}。容忍列缺失。"""
    kos = {}
    if not annotation_table or not os.path.exists(annotation_table):
        return kos
    with open(annotation_table, "r", encoding="utf-8") as f:
        lines = f.read().splitlines()
    if not lines:
        return kos
    header = [h.lower() for h in lines[0].split("\t")]
    ko_col = None
    for i, h in enumerate(header):
        if h.strip() in ("ko", "kegg", "kegg_ko", "k", "ortholog"):
            ko_col = i
            break
    for ln in lines[1:]:
        parts = ln.split("\t")
        if ko_col is None or ko_col >= len(parts):
            continue
        gid = parts[0]
        for ko in parts[ko_col].replace(";", ",").split(","):
            ko = ko.strip().split(":")[-1]  # 兼容 "ko:K00399"
            if ko:
                kos.setdefault(ko, []).append(gid)
    return kos


def infer_lifestyle(annotation_table="", domain=None):
    """扫标记 KO → {lifestyle_hits: {...}, markers_found: [...], domain}。"""
    kos = _read_kos(annotation_table)
    hits = {}
    found = []
    for lifestyle, spec in MARKERS.items():
        matched = spec["ko"] & set(kos)
        if matched:
            hits[lifestyle] = {"desc": spec["desc"], "kos": sorted(matched)}
            found.append(lifestyle)
    return {"domain": domain, "lifestyle_hits": hits,
            "markers_found": found, "n_kos_annotated": len(kos)}


def suggest_profile(domain=None, lifestyle_hits=None):
    """域 + 生活型 → 建议 profile 名（可 None = 交给 agent 决定）。"""
    hits = lifestyle_hits or {}
    for (d, life), prof in _PROFILE_MAP:
        if d == domain and (life in hits if life else not any(
                m in hits for m in MARKERS)):
            if prof:
                return prof
    return None
