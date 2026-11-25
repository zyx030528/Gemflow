#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""analysis.py — 通用 GEM 分析（菌种无关）。

这些函数只对一个「已经装配好培养基」的模型 + 一份候选清单操作，
不关心模型是谁。Windows 上 cobra 的 FVA/敲除默认 spawn 子进程易
MemoryError → processes=1 强制串行。
"""
import cobra
from cobra.flux_analysis import (
    flux_variability_analysis, single_gene_deletion,
    single_reaction_deletion, pfba, find_blocked_reactions,
)

from .io import find_ex
from .medium import (
    apply_profile, base_medium, substrate_panel, AA20, AA_NAME, NUTRIENT_NAMES,
)

_EPS = 1e-9


def optimize(model):
    """最大化当前 objective（调用方负责设 model.objective = bio1）。"""
    return model.optimize()


def fva(model, reaction_filter="exchanges", fraction=1.0):
    """通量变异性分析。reaction_filter: "exchanges"|"all"|"rxn1,rxn2"。"""
    if reaction_filter == "exchanges":
        rxns = [r for r in model.reactions if r.id.startswith("EX_")]
    elif reaction_filter == "all":
        rxns = list(model.reactions)
    else:
        ids = [x.strip() for x in reaction_filter.split(",") if x.strip()]
        rxns = [model.reactions.get_by_id(i) for i in ids if i in model.reactions]

    fv = flux_variability_analysis(model, reaction_list=rxns,
                                   fraction_of_optimum=fraction, processes=1)
    return [
        {"reaction": r.id, "name": r.name,
         "min": round(float(fv.loc[r.id, "minimum"]), 6),
         "max": round(float(fv.loc[r.id, "maximum"]), 6)}
        for r in rxns
    ]


def knockout_essential(model):
    """单基因敲除必需性。返回必需基因列表（生长≈0 的基因）。"""
    wt = model.optimize().objective_value
    gdel = single_gene_deletion(model, processes=1)
    essential = []
    for idset, growth in zip(gdel["ids"], gdel["growth"]):
        if growth < _EPS:
            gid = next(iter(idset))
            g = model.genes.get_by_id(gid)
            essential.append({
                "gene": gid,
                "name": g.name,
                "reactions": [{"id": r.id, "name": r.name} for r in g.reactions],
            })
    essential.sort(key=lambda x: x["gene"])
    return {"growth_rate_wt": round(float(wt), 6),
            "n_genes_total": len(model.genes),
            "n_essential": len(essential),
            "essential": essential}


def substrate_screen(model, profile, substrates=None, uptake_flux=10.0,
                     preserve_medium=False):
    """底物利用筛选：逐个底物作为唯一碳/能源，看能否生长。

    preserve_medium=True 时保留 curated 模型里的 O2/heme 等边界，只把候选
    底物开成唯一碳源；否则按 profile 重置基本培养基。
    """
    if substrates is None:
        substrates = profile.get("substrates_to_test") or substrate_panel()
    rows = []
    for sub in substrates:
        m = model.copy()
        if preserve_medium:
            base_medium(m)
            for cpd in ("cpd00007", "cpd00028"):
                orig = find_ex(model, cpd)
                rr = find_ex(m, cpd)
                if orig is not None and rr is not None and orig.lower_bound < 0:
                    rr.bounds = (-uptake_flux, 0.0)
            # 保留 curated 模型里被显式封死 (0,0) 的交换，避免被 base_medium 重开
            for rr_src in model.reactions:
                if rr_src.id.startswith("EX_") and rr_src.lower_bound == 0 \
                        and rr_src.upper_bound == 0 and rr_src.id in m.reactions:
                    m.reactions.get_by_id(rr_src.id).bounds = (0.0, 0.0)
        else:
            apply_profile(m, profile, with_uptake=False)  # 不开放 profile 碳源
        r = find_ex(m, sub["cpd"])
        if r is None:
            rows.append({"substrate": sub["cpd"], "name": sub.get("name", ""),
                         "growth": 0.0, "feasible": "no_exchange"})
            continue
        r.bounds = (-uptake_flux, 0.0)
        sol = m.optimize()
        g = sol.objective_value if sol.status == "optimal" else 0.0
        rows.append({"substrate": sub["cpd"], "name": sub.get("name", ""),
                     "growth": round(float(g), 6),
                     "feasible": "grows" if g > _EPS else "no_growth"})
    return rows


def _base_name(met):
    """代谢物名字去掉胞外/胞内后缀，用于按名匹配营养物。"""
    name = (met.name or "").strip().lower()
    for suf in ("-e0", "-c0", "_e0", "_c0", "-e", "-c"):
        if name.endswith(suf):
            name = name[: -len(suf)]
    return name.strip()


def discover_nutrients(model):
    """扫描模型所有胞外交换，按名字识别「文献常用营养物」。

    返回 [{cpd, name, category}]（只含模型里确实有胞外交换的那些营养物）。
    类别：vitamin / nucleobase / nucleoside / cofactor。
    用名字精确匹配而不是硬编码 cpd ID，避免 ID 映射出错。
    """
    found = {}
    for r in model.reactions:
        if not r.id.startswith("EX_") or len(r.metabolites) != 1:
            continue
        met = next(iter(r.metabolites))
        bn = _base_name(met)
        if bn in NUTRIENT_NAMES:
            cat, label = NUTRIENT_NAMES[bn]
            cpd = met.id.split("_")[0]
            found.setdefault(cpd, {"cpd": cpd, "name": label, "category": cat})
    return list(found.values())


def auxotrophy_dropone(model, amino_acids=None, extra_nutrients=None,
                       preserve_medium=True, nutrient_uptake=1.0):
    """营养缺陷能力探针（canonical drop-one，与论文 S-Table 一致）。

    在「无机物 + 20 种游离 AA + 文献常用维生素/核碱基/核苷全开」的定义培养基上，
    逐个关闭某一种营养物的摄取看生长：
      mu ≈ 0           → auxotroph（不能自己合成，撤掉就死）
      0 < mu < 0.5×基线 → partial（部分合成）
      mu ≥ 0.5×基线     → prototroph（能自己合成）
      no_exchange      → 模型里没有该营养物的胞外交换，无法用 drop-one 测
    extra_nutrients=None 时自动从模型发现（discover_nutrients）。

    preserve_medium=True 时保留 curated 模型里已经打开的 O2/heme 等 exchange；
    否则 O2 被 base_medium 关掉，好氧菌会出现 mu_base=0、全部假 auxotroph。
    nutrient_uptake 是每种营养物的固定摄取上限；不要用 -1000，否则所有 AA
    同时作为碳源，mu_base 会虚高到 100+，drop-one 失去意义。
    """
    if amino_acids is None:
        amino_acids = [{"cpd": c, "name": AA_NAME[c], "category": "amino_acid"}
                       for c in AA20]
    if extra_nutrients is None:
        extra_nutrients = discover_nutrients(model)
    nutrients = list(amino_acids) + list(extra_nutrients)

    def _bio(m):
        # Use the model's ORIGINAL objective reaction. Many gapseq models use
        # EX_cpd11416_c0 (biomass exchange), not bio1; forcing bio1 can give a
        # 100x different "growth" value.
        pos = [r for r in model.reactions if r.objective_coefficient > 0]
        if pos:
            return m.reactions.get_by_id(pos[0].id)
        if "bio1" in m.reactions:
            return m.reactions.get_by_id("bio1")
        return m.reactions.get_by_id("bio1")

    def complete_medium():
        m = model.copy()
        base_medium(m)               # 无机物开放，其余只出不进
        if preserve_medium:
            # keep O2/heme/other curated uptake boundaries
            for rxn in model.reactions:
                if len(rxn.metabolites) != 1 or rxn.lower_bound >= 0:
                    continue
                met = next(iter(rxn.metabolites))
                if met.compartment not in ("e0", "e"):
                    continue
                cpd = met.id.split("_")[0]
                rr = find_ex(m, cpd)
                if rr is not None:
                    rr.lower_bound = min(rr.lower_bound, rxn.lower_bound)
        for n in nutrients:          # 全部营养物开放为固定摄取
            r = find_ex(m, n["cpd"])
            if r:
                r.lower_bound = -abs(float(nutrient_uptake))
        return m

    m_base = complete_medium()
    m_base.objective = _bio(m_base)
    sol_b = m_base.optimize()
    mu_base = sol_b.objective_value if sol_b.status == "optimal" else 0.0

    rows = []
    for n in nutrients:
        if find_ex(model, n["cpd"]) is None:
            rows.append(dict(n, mu_without=None, level="no_exchange",
                             auxotroph=None))
            continue
        m = complete_medium()
        r = find_ex(m, n["cpd"])
        r.lower_bound = 0.0          # 撤掉这一个营养物
        m.objective = _bio(m)
        sol = m.optimize()
        mu = sol.objective_value if sol.status == "optimal" else 0.0
        if mu < _EPS:
            level = "auxotroph"
        elif mu < 0.5 * mu_base:
            level = "partial"
        else:
            level = "prototroph"
        rows.append(dict(n, mu_without=round(float(mu), 6),
                         level=level, auxotroph=level == "auxotroph"))
    return {"mu_base": round(float(mu_base), 6), "rows": rows}


def pfba_solution(model):
    """Parsimonious FBA：最小总通量解，去掉热力学不可行循环。返回 Solution。"""
    return pfba(model)


def reaction_essentiality(model):
    """单反应缺失必需性。返回必需反应列表（删除后生长≈0）。"""
    wt = model.optimize().objective_value
    rdel = single_reaction_deletion(model, processes=1)
    essential = []
    for idset, growth in zip(rdel["ids"], rdel["growth"]):
        if growth < _EPS:
            rid = next(iter(idset))
            rxn = model.reactions.get_by_id(rid)
            essential.append({"reaction": rid, "name": rxn.name})
    essential.sort(key=lambda x: x["reaction"])
    return {"growth_rate_wt": round(float(wt), 6),
            "n_reactions_total": len(model.reactions),
            "n_essential": len(essential),
            "essential": essential}


def blocked_reactions(model):
    """找出永远无法携带通量的「阻塞反应」（模型质量检查）。

    注：cobra 不同版本 find_blocked_reactions 返回 reaction id 字符串或
    Reaction 对象，这里两种都兼容。
    """
    blocked = find_blocked_reactions(model)
    rows = []
    for r in blocked:
        rid = r.id if hasattr(r, "id") else str(r)
        name = r.name if hasattr(r, "name") else ""
        if not name and rid in model.reactions:
            name = model.reactions.get_by_id(rid).name
        rows.append({"id": rid, "name": name})
    rows.sort(key=lambda x: x["id"])
    return {"n_blocked": len(rows), "blocked": rows}


def shadow_prices(model, solution=None):
    """影子价格：哪个营养物是生长限制因子（价绝对值越大越限制）。

    注：cobra 的 Solution.shadow_prices 键可能是代谢物 id 字符串（不同版本
    行为不一），这里两种都兼容。
    """
    sol = solution if solution is not None else model.optimize()
    out = []
    for met, price in sol.shadow_prices.items():
        if abs(price) > _EPS:
            met_id = met.id if hasattr(met, "id") else str(met)
            name = ""
            if met_id in model.metabolites:
                name = model.metabolites.get_by_id(met_id).name
            out.append({"metabolite": met_id, "name": name,
                        "shadow_price": round(float(price), 6)})
    out.sort(key=lambda x: -abs(x["shadow_price"]))
    return out
