#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dfba.py — 简单动态 FBA（群落时间进程）。

每步固定底物摄取通量上界（由剩余底物量折算），最大化群落生长，
用 μ 指数更新各菌生物量，底物按通量消耗。
"""
import math


def dfba(community, biomass_ids, substrates, total_time, dt):
    """动态 FBA。

    参数：
      biomass_ids  生物量反应 id 列表（各菌）
      substrates   {exchange_rxn_id: 初始底物量}（摄取方向为负）
      total_time   模拟总时长（h），dt 步长（h）
    返回 time series：[{t, biomass:{id:量}, growth_rates:{id:μ}, substrate:{id:余量}, status}]
    """
    steps = int(round(total_time / dt))
    biomass = {b: 1.0 for b in biomass_ids}
    remaining = dict(substrates)
    series = []

    # 保存底物交换反应的原始下界，跑完恢复，避免污染后续分析（真实 bug）。
    saved = {}
    for rid in remaining:
        r = community.reactions.get_by_id(rid)
        if r is not None:
            saved[rid] = r.lower_bound

    try:
        for i in range(steps):
            t = i * dt
            # 每步可摄取通量上界 = 剩余量 / dt（负值 = 摄取方向）
            for rid, amt in remaining.items():
                r = community.reactions.get_by_id(rid)
                if r is not None:
                    r.lower_bound = -amt / dt

            sol = community.optimize()
            if sol.status != "optimal":
                series.append({"t": t, "status": sol.status,
                               "biomass": dict(biomass), "substrate": dict(remaining)})
                break

            rates = {b: sol.fluxes.get(b, 0.0) for b in biomass_ids}
            for b in biomass_ids:
                biomass[b] *= math.exp(rates[b] * dt)
            for rid, amt in list(remaining.items()):
                up = sol.fluxes.get(rid, 0.0)  # 负值 = 摄取
                remaining[rid] = max(0.0, amt + up * dt)

            series.append({"t": t, "status": sol.status,
                           "biomass": dict(biomass),
                           "growth_rates": rates,
                           "substrate": dict(remaining)})
    finally:
        for rid, lb in saved.items():
            community.reactions.get_by_id(rid).lower_bound = lb
    return series
