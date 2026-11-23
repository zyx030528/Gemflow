#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Render the publication-grade gemflow framework figure (SVG + PNG).

Output: reports/gemflow_framework.svg / .png (300 dpi)
"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

plt.rcParams["font.family"] = "sans-serif"
for cand in ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC",
             "DejaVu Sans"):
    try:
        matplotlib.font_manager.findfont(cand, fallback_to_default=False)
        plt.rcParams["font.sans-serif"] = [cand]
        break
    except Exception:
        continue
plt.rcParams["axes.unicode_minus"] = False

C_MAIN = "#2B5C8A"
C_EVID = "#8A6D2B"
C_LOOP = "#8A3B3B"
C_LLM = "#3B6B4F"
C_BG = "#FBFBF8"

fig, ax = plt.subplots(figsize=(14.5, 8.6))
ax.set_xlim(0, 100)
ax.set_ylim(0, 62)
ax.axis("off")
fig.patch.set_facecolor(C_BG)


def box(x, y, w, h, title, lines=(), fc="#FFFFFF", ec=C_MAIN, fs=12):
    p = FancyBboxPatch((x - w / 2, y - h / 2), w, h,
                       boxstyle="round,pad=0.6,rounding_size=1.2",
                       linewidth=1.6, edgecolor=ec, facecolor=fc, zorder=2)
    ax.add_patch(p)
    ax.text(x, y + h / 2 - 1.1, title, ha="center", va="center",
            fontsize=fs, fontweight="bold", color=ec, zorder=3)
    for i, ln in enumerate(lines):
        ax.text(x, y + h / 2 - 3.1 - i * 1.9, ln, ha="center", va="center",
                fontsize=8.2, color="#333333", zorder=3)
    return p


def arrow(x1, y1, x2, y2, color=C_MAIN, style="-", lw=1.8, label="",
          lx=None, ly=None, fs=8.5, lc="#333333"):
    a = FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>",
                        mutation_scale=16, linewidth=lw, color=color,
                        linestyle=style, zorder=1)
    ax.add_patch(a)
    if label:
        ax.text(lx if lx is not None else (x1 + x2) / 2,
                ly if ly is not None else (y1 + y2) / 2 + 0.6,
                label, ha="center", va="center", fontsize=fs, color=lc,
                zorder=3)
    return a


# ---------- main chain ----------
y = 46
box(10, y, 15, 9, "基因组 / 蛋白 FASTA",
    ["genome.fna / .faa"])
arrow(17.8, y, 24.4, y)
box(32, y, 15, 9, "gapseq 重建",
    ["find → 三张表",
     "draft → medium → fill",
     "（官方 CLI 驱动）"])
arrow(39.8, y, 46.4, y)
box(54, y, 15, 9, "证据门控校正 revise",
    ["注释证据（eggNOG/InterPro）",
     "文献事实（三道闸门）",
     "R1–R7 · 无证据不改"], ec=C_EVID)
arrow(61.8, y, 68.4, y)
box(76, y, 15, 9, "分析 · 体检 · 验证",
    ["analyze / memote",
     "validate vs 金标准",
     "金标准：KEIO/EcoCyc/iMR539"])
arrow(83.8, y, 90.4, y)
box(95.5, y, 8, 9, "群落",
    ["MICOM",
     "dFBA"])

# ---------- annotation feeding ----------
box(26, 58, 24, 7, "官方注释", ["eggNOG-mapper · InterProScan"],
    ec="#666666")
arrow(38, 55.2, 52, 51.8, color=C_EVID, label="annotations.tsv", ly=53.8)

# ---------- LLM literature layer ----------
box(54, 24, 34, 7, "LLM 文献层（只做调研，不改模型）",
    ["research：Europe PMC 检索 + 抽取（PMID+原句）",
     "verify-citations：存在性 / 一致性 / 方向",
     "apply-facts：语境过滤（wild_type 才入数据集）"],
    fc="#F3F7F3", ec=C_LLM, fs=12)
arrow(52, 28.6, 52, 41.6, color=C_LLM, label="verified facts",
      lx=55.8, ly=35, lc=C_LLM)

# ---------- evidence correction loop ----------
arrow(76, 41.5, 76, 16.5, color=C_LOOP, style="--")
arrow(76, 16.5, 27, 16.5, color=C_LOOP, style="--")
arrow(27, 16.5, 27, 41.6, color=C_LOOP, style="--")
ax.text(51, 19.2, "review → curate → rebuild（证据校正环）",
        ha="center", fontsize=9.5, color=C_LOOP)

# ---------- title & legend ----------
ax.text(50, 60.6, "gemflow：证据门控的基因组尺度代谢模型工作流",
        ha="center", fontsize=15, fontweight="bold", color="#111111")
ax.text(2, 3.2, "实线 = 数据流；虚线 = 校正反馈环。LLM 只提供带引文的证据，"
                "所有模型修改都由确定性规则执行。",
        ha="left", fontsize=9, color="#555555")

plt.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.01)
out = r"C:\Users\Zhangyuxiang\Desktop\HC1\deepseek-harness\reports"
plt.savefig(out + r"\gemflow_framework.svg", facecolor=C_BG)
plt.savefig(out + r"\gemflow_framework.png", dpi=300, facecolor=C_BG)
print("saved svg + png")
