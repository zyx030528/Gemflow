#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""community.py — 群落模型构建（菌种无关、机器无关）。

核心思想：
  * 每个单菌模型的胞外隔室 e0 重命名成共享腔室 lumen；
  * 胞内隔室（c0/p0…）加物种前缀（sp0_c0 / sp1_c0 …）保持唯一；
  * 于是「EX_x」交换反应从各自的胞外改接到同一个 lumen 代谢物上，
    交叉喂养自动成立：A 菌排进 lumen 的 x，B 菌从 lumen 摄取同一个 x。

合并是手写的（不依赖 cobra 某版本的 merge 语义），对任意 cobra 版本都稳：
按代谢物 id 建一张全局表，同 id 即同一对象（这正是共享 lumen 需要的）。
"""
import cobra

LUMEN = "lumen"


def _split_met(met):
    """ModelSEED 代谢物 id `cpd00001_c0` → (base='cpd00001', comp='c0')。"""
    comp = met.compartment
    if met.id.endswith("_" + comp):
        return met.id[: -len(comp) - 1], comp
    return met.id, comp


def prefix_species(model, tag):
    """给单菌模型加物种前缀：胞内隔室唯一化，胞外 e0 并入共享 lumen。

    原地修改 model，返回 model。
    """
    comp_map = {}
    for cid in list(model.compartments):
        comp_map[cid] = LUMEN if cid == "e0" else "%s_%s" % (tag, cid)

    # 1) 隔室改名（先做，避免后面对 dict 遍历时冲突）
    for cid, new in list(comp_map.items()):
        if cid in model.compartments:
            model.compartments[new] = model.compartments.pop(cid)

    # 2) 代谢物改名
    for met in list(model.metabolites):
        base, old_comp = _split_met(met)
        new_comp = comp_map.get(old_comp, old_comp)
        if old_comp == "e0":
            met.id = "%s_%s" % (base, LUMEN)
        else:
            met.id = "%s_%s_%s" % (tag, base, old_comp)
        met.compartment = new_comp

    # 3) 反应改名
    for rxn in list(model.reactions):
        rxn.id = "%s_%s" % (tag, rxn.id)

    return model


def build_community(models, tags=None, medium=None, objective="sum"):
    """把 N 个单菌模型合并成一个群落模型。

    参数：
      models   已按各自 profile 装配好的 cobra.Model 列表（交换方向已设好）
      tags     物种前缀列表，默认 ["sp0","sp1",...]
      medium   群落从外界摄取的底物：{cpd_base: (lb, ub)}，如 {"cpd11617": (-10, 0)}
      objective 群落目标："sum"（各菌生物量求和）或 {bio_id: weight}
    返回 (community, info)。
      info = {tags, biomass, lumen, exchanges}，供 crossfeed / tradeoff 用。
    """
    if len(models) < 2:
        raise ValueError("群落至少需要 2 个单菌模型")
    tags = tags or ["sp%d" % i for i in range(len(models))]
    if len(tags) != len(models):
        raise ValueError("tags 数量必须等于模型数量")

    for m, tag in zip(models, tags):
        prefix_species(m, tag)

    merged = cobra.Model("community")

    # 隔室（同 id 自动合并）
    for m in models:
        for cid, cname in m.compartments.items():
            merged.compartments.setdefault(cid, cname)

    # 代谢物：按 id 建全局表 → 共享 lumen 代谢物（同 id）自动合一
    met_by_id = {}
    for m in models:
        for met in m.metabolites:
            if met.id not in met_by_id:
                met_by_id[met.id] = cobra.Metabolite(
                    met.id, name=met.name, compartment=met.compartment)

    # 反应：重建 + 重接代谢物
    exchanges = []  # (reaction_id, lumen_metabolite_id)
    for m in models:
        for rxn in m.reactions:
            nr = cobra.Reaction(rxn.id)
            nr.name = rxn.name
            nr.lower_bound, nr.upper_bound = rxn.lower_bound, rxn.upper_bound
            stoich = {met_by_id[met.id]: c for met, c in rxn.metabolites.items()}
            nr.add_metabolites(stoich)
            merged.add_reactions([nr])
            # 目标系数不在此设：cobra 要求反应已挂 model 才能设 objective，
            # 统一交给末尾的 set_objective 处理。
            # 记录交换反应（连到 lumen 的单一代谢物反应）
            if len(stoich) == 1:
                only = next(iter(stoich))
                if only.compartment == LUMEN:
                    exchanges.append((rxn.id, only.id))

    info = {
        "tags": tags,
        "biomass": ["%s_bio1" % t for t in tags],
        "lumen": LUMEN,
        "exchanges": exchanges,
    }

    # 群落培养基（从外界摄取）
    if medium:
        add_lumen_medium(merged, medium)

    # 目标
    if objective == "sum":
        set_objective(merged, {b: 1.0 for b in info["biomass"]})
    elif isinstance(objective, dict):
        set_objective(merged, objective)

    return merged, info


def add_lumen_medium(community, uptake):
    """给 lumen 加环境交换（群落从外界摄取的底物）。

    uptake: {cpd_base: (lb, ub)}，如 {"cpd11617": (-10, 0)}。
    返回新增/改写的交换反应 id 列表。
    """
    from gemflow.core.medium import INORGANIC

    full = dict(uptake)
    # 默认开放无机盐摄取（任何群落都需要），除非显式覆盖
    for cpd in INORGANIC:
        full.setdefault(cpd, (-1000.0, 0.0))

    added = []
    for cpd, (lb, ub) in full.items():
        met_id = "%s_%s" % (cpd, LUMEN)
        if met_id not in community.metabolites:
            continue
        rid = "EX_comm_%s" % cpd
        if rid in community.reactions:
            community.reactions.get_by_id(rid).bounds = (lb, ub)
        else:
            r = cobra.Reaction(rid)
            r.add_metabolites({community.metabolites.get_by_id(met_id): -1.0})
            r.bounds = (lb, ub)
            community.add_reactions([r])
        added.append(rid)
    return added


def set_objective(community, weights):
    """设群落目标 = 各菌生物量加权和。weights: {bio_reaction_id: weight}。"""
    for r in community.reactions:
        r.objective_coefficient = 0.0
    for bid, w in weights.items():
        if bid in community.reactions:
            community.reactions.get_by_id(bid).objective_coefficient = float(w)
    return community


def growth(community, weights=None):
    """最大化群落生物量。weights=None 则各菌等权。返回 cobra Solution。"""
    if weights is None:
        bios = [r.id for r in community.reactions if r.id.endswith("_bio1")]
        weights = {b: 1.0 for b in bios}
    set_objective(community, weights)
    return community.optimize()


def crossfeed(community, solution=None, tol=1e-8):
    """检测跨种代谢物交换：谁往 lumen 排（flux>0）、谁从 lumen 吃（flux<0）。

    返回 [{metabolite, exported_by:[(rxn,flux)], imported_by:[(rxn,flux)], net}]，
    只保留「既有排出者又有摄取者」的真交叉喂养代谢物。
    """
    sol = solution if solution is not None else community.optimize()
    if sol.status != "optimal":
        return []

    flows = {}
    for rxn in community.reactions:
        if len(rxn.metabolites) != 1:
            continue
        met = next(iter(rxn.metabolites))
        if met.compartment != LUMEN:
            continue
        f = sol.fluxes.get(rxn.id, 0.0)
        if abs(f) < tol:
            continue
        flows.setdefault(met.id, []).append((rxn.id, f))

    out = []
    for met_id, entries in flows.items():
        exporters = [(r, f) for r, f in entries if f > tol]
        importers = [(r, f) for r, f in entries if f < -tol]
        if exporters and importers:
            out.append({
                "metabolite": met_id,
                "exported_by": sorted(exporters, key=lambda x: -x[1]),
                "imported_by": sorted(importers, key=lambda x: x[1]),
                "net": sum(f for _, f in entries),
            })
    return out
