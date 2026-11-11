#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""thermo.py — 通用氧化还原热力学引擎（菌种无关）。

H2 只是众多电子受体/供体中的一个案例，不是全部。这里给出的是
「任意供体/受体对」的平衡产物活度阈值：

    donor_red + acceptor_ox  ->  donor_ox + acceptor_red
    ΔG°' = -n·F·(E°'(acceptor) - E°'(donor))
    平衡产物活度（气相则单位 atm） p_max = exp(-ΔG°'/RT) = exp(nF·ΔE°/RT)

判断：p_max > 生理浓度 ⇒ 该步永远放能；p_max 小 ⇒ 产物积累会抑制该步。
SC1 的 H2 问题就是 (NADH 或 Fd → H+/H2) 这一个组合的特例。
"""
import math

# 常数
R = 8.314462618        # J/(mol·K)
T = 298.15             # K（25 °C）
F = 96485.33212        # C/mol
RT_F = R * T / F

# 常见氧化还原对的标准还原电位 E°'（V，pH 7 / 25 °C）。
# n = 该半反应转移电子数；phase = 产物相（gas → 阈值单位 atm）。
# 值因菌种/铁硫簇环境而异（尤其铁氧还蛋白 -0.45~-0.40），供体归属须与文献对齐。
COUPLES = {
    "Fd_ox/Fd_red":      {"E0": -0.45, "n": 2, "phase": "sol",
                          "note": "2[4Fe-4S] 铁氧还蛋白，E0 因菌种而异"},
    "Fd_ox/Fd_red_cons": {"E0": -0.40, "n": 2, "phase": "sol",
                          "note": "铁氧还蛋白保守取值"},
    "H+/H2":             {"E0": -0.414, "n": 2, "phase": "gas",
                          "note": "2H+ + 2e- -> H2"},
    "F420/F420H2":       {"E0": -0.36, "n": 2, "phase": "sol"},
    "NAD+/NADH":         {"E0": -0.32, "n": 2, "phase": "sol"},
    "NADP+/NADPH":       {"E0": -0.32, "n": 2, "phase": "sol"},
    "CO2/acetate":       {"E0": -0.29, "n": 8, "phase": "sol"},
    "CO2/CH4":           {"E0": -0.24, "n": 8, "phase": "gas"},
    "SO4/H2S":           {"E0": -0.22, "n": 8, "phase": "gas"},
    "FMN/FMNH2":         {"E0": -0.19, "n": 2, "phase": "sol"},
    "fumarate/succinate":{"E0": 0.03,  "n": 2, "phase": "sol"},
    "ubiquinone/UQH2":   {"E0": 0.11,  "n": 2, "phase": "sol"},
    "NO3/NH4":           {"E0": 0.36,  "n": 8, "phase": "sol"},
    "NO3/NO2":           {"E0": 0.42,  "n": 2, "phase": "sol"},
    "O2/H2O":            {"E0": 0.82,  "n": 4, "phase": "gas"},
}

# 向后兼容：旧代码直接用 E0_H2
E0_H2 = COUPLES["H+/H2"]["E0"]


def threshold(donor, acceptor):
    """任意供体→受体对的平衡产物活度阈值。

    donor/acceptor 是 COUPLES 的键（如 "NAD+/NADH", "H+/H2"）。
    返回产物活度阈值；产物为气相时单位 atm。
    n 取受体半反应电子数（供体/受体电子数不等时需自行配平，这里按受体算）。
    """
    d = COUPLES[donor]
    a = COUPLES[acceptor]
    dE = a["E0"] - d["E0"]
    n = a["n"]
    return math.exp(n * F * dE / (R * T))


def exergonic_at(donor, acceptor, product_activity=1.0):
    """在给定产物活度（气相 atm / 液相 M）下，该氧化还原步是否放能。"""
    return threshold(donor, acceptor) > product_activity


def h2_thresholds():
    """特例：各电子供体产 H2 的 p_H2,max（atm / Pa）。

    供体电位越负越抗 H2 抑制。保留此函数仅为向后兼容；
    通用等价写法是 threshold(donor, "H+/H2")。
    """
    donors = [
        ("Fd (ferredoxin, E0=-0.45 V)", "Fd_ox/Fd_red"),
        ("Fd (conservative, E0=-0.40 V)", "Fd_ox/Fd_red_cons"),
        ("F420 (E0=-0.36 V)", "F420/F420H2"),
        ("NAD(P)H (E0=-0.32 V)", "NAD+/NADH"),
    ]
    rows = []
    for name, key in donors:
        p_atm = threshold(key, "H+/H2")
        rows.append({
            "donor": name,
            "E0_V": COUPLES[key]["E0"],
            "p_H2_max_atm": round(p_atm, 4),
            "p_H2_max_Pa": round(p_atm * 101325.0, 1),
            "exergonic_at_1atm": bool(p_atm > 1.0),
        })
    return rows
