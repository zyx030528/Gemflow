#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow framework figure v4 — white background, arrows never overlap
boxes, correction + literature loops emphasized.

Layout (canvas 100x62):
  main chain (y=50): genome -> find -> revise -> build -> memote ->
                     analyze/validate -> community
  top band (y=59.5): official annotation feeding find
  mid band (y=30):   LLM literature layer feeding revise
  bottom band (y=14): correction loop (review -> curate -> rebuild -> find)
  ablation feedback: validate -> LLM layer (dashed)
"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

plt.rcParams["font.family"] = "sans-serif"
for cand in ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "DejaVu Sans"):
    try:
        matplotlib.font_manager.findfont(cand, fallback_to_default=False)
        plt.rcParams["font.sans-serif"] = [cand]
        break
    except Exception:
        continue
plt.rcParams["axes.unicode_minus"] = False

C_MAIN = "#2B5C8A"
C_EVID = "#8A6D2B"
C_LOOP = "#C0392B"
C_LLM = "#1E7A46"
C_FILE = "#555555"
C_BG = "#FFFFFF"

fig, ax = plt.subplots(figsize=(15.5, 9.5))
ax.set_xlim(0, 100)
ax.set_ylim(0, 62)
ax.axis("off")
fig.patch.set_facecolor(C_BG)


def box(x, y, w, h, title, lines=(), fc="#FFFFFF", ec=C_MAIN, fs=11,
        mono_lines=()):
    p = FancyBboxPatch((x - w / 2, y - h / 2), w, h,
                       boxstyle="round,pad=0.5,rounding_size=1.0",
                       linewidth=1.6, edgecolor=ec, facecolor=fc, zorder=3)
    ax.add_patch(p)
    ax.text(x, y + h / 2 - 1.0, title, ha="center", va="center",
            fontsize=fs, fontweight="bold", color=ec, zorder=4)
    i = 1
    for ln in lines:
        ax.text(x, y + h / 2 - 2.0 - i * 1.8, ln, ha="center", va="center",
                fontsize=7.6, color="#333333", zorder=4)
        i += 1
    for ln in mono_lines:
        ax.text(x, y - h / 2 + 1.2, ln, ha="center", va="top",
                fontsize=6.4, family="monospace", color=ec, zorder=4)
    return p


def chip(x, y, w, h, text):
    p = FancyBboxPatch((x - w / 2, y - h / 2), w, h,
                       boxstyle="round,pad=0.3,rounding_size=0.8",
                       linewidth=1.0, edgecolor=C_FILE,
                       facecolor="#F4F4F0", zorder=3)
    ax.add_patch(p)
    ax.text(x, y, text, ha="center", va="center", fontsize=6.6,
            color="#333333", zorder=4)
    return p


def arrow(x1, y1, x2, y2, color=C_MAIN, style="-", lw=2.2, label="",
          lx=None, ly=None, fs=8.5, lc=None):
    a = FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>",
                        mutation_scale=16, linewidth=lw, color=color,
                        linestyle=style, zorder=2)
    ax.add_patch(a)
    if label:
        ax.text(lx if lx is not None else (x1 + x2) / 2,
                ly if ly is not None else (y1 + y2) / 2 + 0.5,
                label, ha="center", va="center", fontsize=fs,
                color=lc or color, zorder=4)
    return a


# ---------------- main chain (y=50, w=11, gap=2 -> arrows never touch boxes)
y1 = 50
chip(8, y1, 11, 8, "genome.fna")
box(21, y1, 11, 9, "① find", ["gapseq find · -v 2", "三张表"],
    mono_lines=("gemflow run -e -i",))
box(34, y1, 11, 9, "② revise", ["注释证据校正", "R1–R7 · 无证据不改"],
    ec=C_EVID, mono_lines=("gemflow revise --apply",))
box(47, y1, 11, 9, "③ build", ["draft→medium→fill"],
    mono_lines=("gemflow build",))
box(60, y1, 11, 9, "④ memote", ["官方质检 score"],
    ec="#6B6B8A", mono_lines=("gemflow memote",))
box(73, y1, 11, 9, "⑤ analyze·validate", ["vs 金标准（实验）"],
    ec=C_EVID, mono_lines=("gemflow validate",))
box(86, y1, 11, 9, "⑥ community", ["MICOM 静态", "dFBA 动态"],
    mono_lines=("gemflow community",))

for x1, x2 in ((13.5, 15.5), (26.5, 28.5), (39.5, 41.5), (52.5, 54.5),
               (65.5, 67.5), (78.5, 80.5)):
    arrow(x1, y1, x2, y1)

# ---------------- top band: annotation ----------------
box(21, 59.5, 22, 6, "官方注释", ["eggNOG-mapper · InterProScan"],
    ec="#777777", fs=10)
arrow(21, 56.4, 21, 54.6, color="#777777")

# ---------------- mid band: LLM literature layer ----------------
box(48, 30, 28, 10, "LLM 文献层（只做调研，不改模型）", [
    "research：Europe PMC 检索 + 抽取（PMID+原句）",
    "verify：存在性 / 一致性 / 方向",
    "apply：语境过滤（wild_type 才入数据集）"],
    fc="#F2F8F4", ec=C_LLM, fs=11)
arrow(48, 25, 34, 45.5, color=C_LLM, label="verified facts", lx=44, ly=36.5)

# ---------------- ablation feedback (validate -> LLM) ----------------
arrow(79, 54.5, 79, 25, color=C_LLM, style="--", lw=1.8)
arrow(79, 25, 62, 25, color=C_LLM, style="--", lw=1.8)
ax.text(70.5, 23.2, "A/B/C 消融", ha="center", fontsize=8.5, color=C_LLM)

# ---------------- correction loop (bottom) ----------------
box(34, 14, 30, 7, "review → curate → rebuild（证据校正环）", [
    "不一致 → R3 seal · R2/R7 补反应 → 回注重建"],
    fc="#FDF3F2", ec=C_LOOP, fs=11)
arrow(73, 45.5, 73, 10.5, color=C_LOOP, style="--", lw=2.4)
arrow(73, 10.5, 49, 10.5, color=C_LOOP, style="--", lw=2.4)
arrow(49, 10.5, 49, 12.5, color=C_LOOP, style="--", lw=2.4)
arrow(21, 17.5, 21, 45.5, color=C_LOOP, style="--", lw=2.4)
ax.text(61, 12.6, "不一致 → 校正", ha="center", fontsize=9.5, color=C_LOOP)
ax.text(19, 31, "回注\n重建", ha="center", fontsize=8.5, color=C_LOOP)

# ---------------- title & legend ----------------
ax.text(50, 62.4, "gemflow：证据门控的基因组尺度代谢模型工作流",
        ha="center", fontsize=15, fontweight="bold", color="#111111")
ax.text(2, 4.0, "蓝框 = gemflow 步骤（框内为对应命令）；灰片 = 中间产物；"
                "绿 = LLM 文献层；红虚线 = 证据校正环（不一致 → 校正 → 回注）。",
        ha="left", fontsize=9, color="#555555")
ax.text(2, 1.8, "LLM 只提供带引文的证据；所有模型修改由确定性规则执行；"
                "金标准只来自实验数据。",
        ha="left", fontsize=9, color="#555555")

plt.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.01)
out = r"C:\Users\Zhangyuxiang\Desktop\HC1\deepseek-harness\gemflow-skill\docs\figures"
plt.savefig(out + r"\gemflow_framework.svg", facecolor=C_BG)
plt.savefig(out + r"\gemflow_framework.png", dpi=300, facecolor=C_BG)
print("saved v4 svg + png")
