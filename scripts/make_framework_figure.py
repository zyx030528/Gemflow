#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Render the detailed gemflow framework figure (SVG + PNG).

Chain: genome -> find -> revise(证据门控) -> draft/fill -> memote ->
analyze/validate -> community, plus the correction loop and the LLM
literature layer with its three gates.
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

fig, ax = plt.subplots(figsize=(15.0, 9.0))
ax.set_xlim(0, 100)
ax.set_ylim(0, 62)
ax.axis("off")
fig.patch.set_facecolor(C_BG)


def box(x, y, w, h, title, lines=(), fc="#FFFFFF", ec=C_MAIN, fs=11.5):
    p = FancyBboxPatch((x - w / 2, y - h / 2), w, h,
                       boxstyle="round,pad=0.6,rounding_size=1.2",
                       linewidth=1.6, edgecolor=ec, facecolor=fc, zorder=2)
    ax.add_patch(p)
    ax.text(x, y + h / 2 - 1.1, title, ha="center", va="center",
            fontsize=fs, fontweight="bold", color=ec, zorder=3)
    for i, ln in enumerate(lines):
        ax.text(x, y + h / 2 - 3.1 - i * 1.9, ln, ha="center", va="center",
                fontsize=8.0, color="#333333", zorder=3)
    return p


def arrow(x1, y1, x2, y2, color=C_MAIN, style="-", lw=1.8):
    a = FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>",
                        mutation_scale=16, linewidth=lw, color=color,
                        linestyle=style, zorder=1)
    ax.add_patch(a)
    return a


# ---------- row 1: reconstruction + evidence-gated correction ----------
y = 46
box(9, y, 14, 9, "基因组 / 蛋白 FASTA", ["genome.fna/.faa"])
arrow(16, y, 20, y)
box(27, y, 14, 9, "gapseq find", ["三张表", "(官方 CLI)"])
arrow(34, y, 38, y)
box(45, y, 14, 9, "证据门控校正 revise", [
    "注释证据 eggNOG/InterPro",
    "文献事实：存在/一致/语境",
    "R1–R7 · 无证据不改"], ec=C_EVID)
arrow(52, y, 56, y)
box(63, y, 14, 9, "draft → medium → fill", [
    "官方 gapseq",
    "实验培养基可选"])

# ---------- row 2: quality + validation + community ----------
y2 = 30
box(47, y2, 14, 9, "MEMOTE 体检", ["质检 score",
                                "failed 清单"], ec="#6B6B8A")
box(64, y2, 14, 9, "分析 · 验证", ["analyze / validate",
                                "金标准：KEIO/EcoCyc/iMR539"])
box(81, y2, 14, 9, "群落模拟", ["MICOM 静态",
                              "dFBA 动态"])
arrow(63, 41.5, 48, 34.5)
arrow(54, y2, 57, y2)
arrow(71, y2, 74, y2)

# ---------- annotation feeding ----------
box(27, 58, 24, 7, "官方注释", ["eggNOG-mapper · InterProScan"],
    ec="#666666")
arrow(39, 55.2, 45, 51.8, color=C_EVID)

# ---------- LLM literature layer ----------
box(45, 18, 34, 7, "LLM 文献层（只做调研，不改模型）", [
    "research：Europe PMC 检索 + 抽取（PMID+原句）",
    "verify-citations：存在性 / 一致性 / 方向",
    "apply-facts：语境过滤（wild_type 才入数据集）"],
    fc="#F3F7F3", ec=C_LLM, fs=11.5)
arrow(45, 21.5, 45, 41.5, color=C_LLM)
ax.text(49, 31, "verified facts", fontsize=8.5, color=C_LLM)

# ---------- correction loop ----------
box(20, 18, 14, 7, "curate / rebuild", ["review→curate",
                                        "R3 seal · R2/R7 补反应"], ec=C_LOOP)
arrow(64, 25.5, 64, 11, color=C_LOOP, style="--")
arrow(64, 11, 27, 11, color=C_LOOP, style="--")
arrow(27, 11, 27, 18, color=C_LOOP, style="--")
arrow(20, 21.5, 20, 41.5, color=C_LOOP, style="--")
ax.text(45, 9.6, "review → curate → rebuild（证据校正环）",
        ha="center", fontsize=9.5, color=C_LOOP)

# ---------- ablation feedback ----------
ax.text(64, 7.2, "三层消融 A/B/C 评估两层增益",
        ha="center", fontsize=8.8, color="#555555")

# ---------- title & legend ----------
ax.text(50, 60.6, "gemflow：证据门控的基因组尺度代谢模型工作流",
        ha="center", fontsize=15, fontweight="bold", color="#111111")
ax.text(2, 3.2, "实线 = 数据流；虚线 = 校正反馈环。LLM 只提供带引文的证据，"
                "所有模型修改都由确定性规则执行；金标准只来自实验数据。",
        ha="left", fontsize=9, color="#555555")

plt.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.01)
out = r"C:\Users\Zhangyuxiang\Desktop\HC1\deepseek-harness\gemflow-skill\docs\figures"
plt.savefig(out + r"\gemflow_framework.svg", facecolor=C_BG)
plt.savefig(out + r"\gemflow_framework.png", dpi=300, facecolor=C_BG)
print("saved svg + png")
