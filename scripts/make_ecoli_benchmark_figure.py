#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""E. coli benchmark 出图 —— 读 benchmark.json + essentiality.json，出汇报图。

用法：python scripts/make_ecoli_benchmark_figure.py --benchmark-dir <dir>
输出：benchmark_radar.png + benchmark_bars.png
"""
import argparse
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--benchmark-dir", required=True)
    a = ap.parse_args()
    bdir = a.benchmark_dir

    with open(os.path.join(bdir, "benchmark.json"), encoding="utf-8") as f:
        b = json.load(f)
    e = {}
    ep = os.path.join(bdir, "essentiality.json")
    if os.path.exists(ep):
        with open(ep, encoding="utf-8") as f:
            e = json.load(f)

    models = [m for m in ("gemflow-A", "gemflow-B", "iML1515")
              if m in b.get("substrate", {}) or m in e]
    colors = {"gemflow-A": "#E07B54", "gemflow-B": "#3B7DD8", "iML1515": "#2FA36B"}

    metrics = ["底物acc", "营养缺陷acc", "必需性sens", "必需性spec", "生长率吻合"]
    data = {}
    for m in models:
        sub_acc = b["substrate"].get(m, {}).get("acc", 0.0)
        aux_acc = b["auxotrophy"].get(m, {}).get("acc", 0.0)
        es = e.get(m, {})
        sens = es.get("sens", 0.0)
        spec = es.get("spec", 0.0)
        g = b["growth"].get(m, 0.0)
        meas = b["growth"].get("measured", 0.7)
        growth_fit = max(0.0, 1.0 - abs(g - meas) / meas)
        data[m] = [sub_acc, aux_acc, sens, spec, growth_fit]

    # 雷达图
    N = len(metrics)
    angles = np.linspace(0, 2 * np.pi, N, endpoint=False).tolist()
    angles += angles[:1]
    fig, ax = plt.subplots(figsize=(7, 7), subplot_kw=dict(polar=True))
    for m in models:
        vals = data[m] + data[m][:1]
        ax.plot(angles, vals, label=m, color=colors.get(m, "gray"), linewidth=2)
        ax.fill(angles, vals, color=colors.get(m, "gray"), alpha=0.12)
    ax.set_xticks(angles[:-1])
    ax.set_xticklabels(metrics, fontsize=11)
    ax.set_ylim(0, 1)
    ax.set_yticks([0.2, 0.4, 0.6, 0.8, 1.0])
    ax.set_yticklabels(["0.2", "0.4", "0.6", "0.8", "1.0"], fontsize=8, color="gray")
    ax.set_title("gemflow vs iML1515 — 四金标准对比", fontsize=14, pad=20)
    ax.legend(loc="upper right", bbox_to_anchor=(1.25, 1.1), fontsize=10)
    fig.tight_layout()
    fig.savefig(os.path.join(bdir, "benchmark_radar.png"), dpi=150, bbox_inches="tight")
    plt.close(fig)
    print("saved benchmark_radar.png")

    # 分组柱状图
    fig2, axes = plt.subplots(1, 3, figsize=(14, 4.2))
    for i, (title, key) in enumerate([("基因必需性 灵敏度(sens)", "sens"),
                                      ("基因必需性 特异性(spec)", "spec"),
                                      ("底物利用 acc", "sub_acc")]):
        ax = axes[i]
        if key == "sub_acc":
            vals = [b["substrate"].get(m, {}).get("acc", 0.0) for m in models]
        else:
            vals = [e.get(m, {}).get(key, 0.0) for m in models]
        ax.bar(models, vals, color=[colors[m] for m in models])
        ax.set_title(title, fontsize=12)
        ax.set_ylim(0, 1)
        for j, v in enumerate(vals):
            ax.text(j, v + 0.02, f"{v:.2f}", ha="center", fontsize=10)
        ax.tick_params(axis="x", rotation=15)
    fig2.suptitle("关键指标三方对比", fontsize=14)
    fig2.tight_layout()
    fig2.savefig(os.path.join(bdir, "benchmark_bars.png"), dpi=150, bbox_inches="tight")
    plt.close(fig2)
    print("saved benchmark_bars.png")


if __name__ == "__main__":
    main()
