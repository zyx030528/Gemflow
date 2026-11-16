#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ratio.py — 群落物种比例 / 生长 tradeoff 分析。

SC1:MC3 40:60 那套「内禀慢生长 + H2 平衡推比例」的逻辑在这里泛化成两个通用工具：
  tradeoff     扫两菌生物量目标权重 → 可行生长 Pareto 前沿
  ratio_sweep  固定一菌生物量通量，扫两菌相对比例 → 找可行比例区间
"""
from .community import set_objective


def tradeoff(community, bio_a, bio_b, n=21):
    """扫描两菌生物量目标权重（Pareto tradeoff）。

    返回 [{wa, wb, status, growth_a, growth_b, total}]。
    wa 从 1→0，wb 从 0→1，覆盖所有「偏 A ↔ 偏 B」的目标组合。
    """
    results = []
    for i in range(n):
        wa = 1.0 - i / (n - 1)
        wb = 1.0 - wa
        set_objective(community, {bio_a: wa, bio_b: wb})
        sol = community.optimize()
        results.append({
            "wa": round(wa, 3), "wb": round(wb, 3),
            "status": sol.status,
            "growth_a": sol.fluxes.get(bio_a, 0.0) if sol.status == "optimal" else None,
            "growth_b": sol.fluxes.get(bio_b, 0.0) if sol.status == "optimal" else None,
            "total": sol.objective_value if sol.status == "optimal" else None,
        })
    return results


def ratio_range(community, bio_a, bio_b, min_total=1e-4, steps=101):
    """Feasible biomass-ratio interval for a two-member community.

    ratio = bio_a / (bio_a + bio_b). For each ratio, constrain
    bio_a = r/(1-r) * bio_b and test whether the community can grow at all.
    This is a feasibility scan (not a MILP), which is sufficient for reporting
    whether an observed ratio such as 40:60 lies inside the feasible set.
    """
    rows = []
    feasible = []
    for i in range(steps):
        r = i / (steps - 1)
        with community as ctx:
            a = ctx.reactions.get_by_id(bio_a)
            b = ctx.reactions.get_by_id(bio_b)
            if r <= 0:
                a.lower_bound = a.upper_bound = 0.0
            elif r >= 1:
                b.lower_bound = b.upper_bound = 0.0
            else:
                # bio_a - r/(1-r) * bio_b = 0
                expr = a.flux_expression - (r / (1.0 - r)) * b.flux_expression
                ctx.add_cons_vars(ctx.problem.Constraint(expr, lb=0.0, ub=0.0))
            sol = ctx.optimize()
            total = (sol.fluxes.get(bio_a, 0.0) + sol.fluxes.get(bio_b, 0.0)
                     if sol.status == "optimal" else None)
        ok = sol.status == "optimal" and total is not None and total >= min_total
        rows.append({"ratio": round(r, 3), "status": sol.status,
                     "total": round(float(total), 6) if total is not None else None,
                     "feasible": bool(ok)})
        if ok:
            feasible.append(r)
    return {
        "min": round(min(feasible), 3) if feasible else None,
        "max": round(max(feasible), 3) if feasible else None,
        "n_feasible": len(feasible),
        "rows": rows,
    }


def ratio_sweep(community, bio_fixed, bio_variable, fixed_value,
                ratios=("0.1", "0.25", "0.5", "1", "2", "4", "10")):
    """固定一菌生长率，扫两菌比例（= 可变菌/固定菌），看哪些比例群落可行。

    用法（SC1:MC3）：bio_fixed=SC1 bio、fixed_value=SC1 实测慢生长 μ，
    扫 MC3:SC1 比例，记录每个比例下 MC3 生长率 → 再配合 crossfeed 的 H2 净通量
    找「H2 平衡」对应的那个比例（40:60）。

    ratio = 可变菌生物量 / 固定菌生物量（对每个 ratio 加约束 bio_var = ratio * bio_fixed）。
    返回 [{ratio, status, growth_fixed, growth_variable}]。
    """
    results = []
    for r in ratios:
        r = float(r)
        # 约束 bio_var = ratio * bio_fixed（用比例约束反应重写为线性约束）
        with community as ctx:
            fix = ctx.reactions.get_by_id(bio_fixed)
            var = ctx.reactions.get_by_id(bio_variable)
            var.lower_bound = var.upper_bound = fixed_value * r
            fix.lower_bound = fix.upper_bound = fixed_value
            sol = ctx.optimize()
        results.append({
            "ratio": r,
            "status": sol.status,
            "growth_fixed": sol.fluxes.get(bio_fixed, 0.0) if sol.status == "optimal" else None,
            "growth_variable": sol.fluxes.get(bio_variable, 0.0) if sol.status == "optimal" else None,
        })
    return results
