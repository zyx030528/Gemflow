#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gapseq-style detailed gemflow framework figure.

Two snake rows of step boxes (each annotated with its gemflow command),
file chips between stages, a top band with annotation + LLM literature
layer, and a dashed correction loop. Outputs SVG + PNG(300dpi).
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

C_STEP = "#2B5C8A"   # gemflow 步骤
C_FILE = "#666666"   # 中间产物
C_LOOP = "#8A3B3B"   # 校正环
C_LLM = "#3B6B4F"    # LLM 层
C_BG = "#FBFBF8"

fig, ax = plt.subplots(figsize=(15.5, 9.5))
ax.set_xlim(0, 100)
ax.set_ylim(0, 63)
ax.axis("off")
fig.patch.set_facecolor(C_BG)


def box(x, y, w, h, title, lines=(), fc="#FFFFFF", ec=C_STEP, fs=10.5,
        mono_lines=()):
    p = FancyBboxPatch((x - w / 2, y - h / 2), w, h,
                       boxstyle="round,pad=0.5,rounding_size=1.0",
                       linewidth=1.5, edgecolor=ec, facecolor=fc, zorder=2)
    ax.add_patch(p)
    ax.text(x, y + h / 2 - 1.0, title, ha="center", va="center",
            fontsize=fs, fontweight="bold", color=ec, zorder=3)
    i = 1
    for ln in lines:
        ax.text(x, y + h / 2 - 2.0 - i * 1.7, ln, ha="center", va="center",
                fontsize=7.6, color="#333333", zorder=3)
        i += 1
    for ln in mono_lines:
        ax.text(x, y - h / 2 + 1.0 - (len(mono_lines) - 1) * 1.4 +
                mono_lines.index(ln) * 1.4 + 0.2, ln, ha="center", va="top",
                fontsize=6.6, family="monospace", color=C_STEP, zorder=3)


def chip(x, y, w, h, text, ec=C_FILE):
    p = FancyBboxPatch((x - w / 2, y - h / 2), w, h,
                       boxstyle="round,pad=0.35,rounding_size=0.9",
                       linewidth=1.0, edgecolor=ec, facecolor="#F2F2EE",
                       zorder=2)
    ax.add_patch(p)
    ax.text(x, y, text, ha="center", va="center", fontsize=6.8,
            color="#444444", zorder=3)


def arrow(x1, y1, x2, y2, color=C_STEP, style="-", lw=1.6):
    a = FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>",
                        mutation_scale=13, linewidth=lw, color=color,
                        linestyle=style, zorder=1)
    ax.add_patch(a)
    return a


# ================= row 1: reconstruction =================
y1 = 50
chip(6, y1, 11, 7, "genome.fna")
box(20, y1, 11, 9, "① find",
    ["官方注释 →", "gapseq find"],
    mono_lines=("gemflow run -e -i",))
chip(33, y1, 10, 7, "三张表.tbl")
box(46, y1, 11, 9, "② revise",
    ["R1–R7", "无证据不改"], ec=C_LLM,
    mono_lines=("gemflow revise",))
chip(59, y1, 10, 7, "修订三张表")
box(72, y1, 11, 9, "③ build",
    ["draft→medium→fill", "gapseq 官方"],
    mono_lines=("gemflow build",))
chip(85, y1, 9, 7, "model.xml")

arrow(11.5, y1, 14.5, y1)
arrow(25.5, y1, 28, y1)
arrow(38, y1, 40.5, y1)
arrow(51.5, y1, 54, y1)
arrow(64, y1, 66.5, y1)
arrow(77.5, y1, 80.5, y1)

# ================= row 2: quality/validation/community =================
y2 = 30
# bus from model.xml down and left into row 2
arrow(85, 45.5, 85, 40)
arrow(85, 40, 25.5, 40)
arrow(25.5, 40, 25.5, 34.5)

box(20, y2, 11, 9, "④ memote", ["官方质检", "score/failed"],
    mono_lines=("gemflow memote",))
box(33, y2, 11, 9, "⑤ analyze", ["底物/营养缺陷/", "FVA/敲除/热力学"],
    mono_lines=("gemflow analyze",))
box(46, y2, 11, 9, "⑥ validate", ["vs 金标准", "KEIO/EcoCyc/iMR539"],
    mono_lines=("gemflow validate",))
box(59, y2, 11, 9, "⑦ community", ["MICOM 静态", "dFBA 动态"],
    mono_lines=("gemflow community",))
chip(72, y2, 9, 7, "群落结果")

arrow(25.5, y2, 27.5, y2)
arrow(38.5, y2, 40.5, y2)
arrow(51.5, y2, 53.5, y2)
arrow(64.5, y2, 67.5, y2)

# ================= top band: annotation + LLM layer =================
box(20, 59, 24, 7, "官方注释", ["eggNOG-mapper · InterProScan"], ec="#777777")
arrow(20, 55.5, 20, 54.5, color="#777777")

box(58, 59, 26, 7, "LLM 文献层（不改模型）", [
    "research → verify → apply",
    "三道闸门：存在性 / 一致性 / 语境"], fc="#F3F7F3", ec=C_LLM)
arrow(50, 55.5, 50, 54.5, color=C_LLM)
ax.text(55, 58.2, "verified facts", fontsize=7.5, color=C_LLM)

# ================= correction loop (bottom) =================
box(34, 13, 26, 7, "review → curate → rebuild", ["证据校正环",
                                                "R3 seal · R2/R7 补反应"],
    fc="#FDF5F5", ec=C_LOOP)
arrow(46, 25.5, 46, 16.5, color=C_LOOP, style="--")
arrow(25, 16.5, 25, 45.5, color=C_LOOP, style="--")
ax.text(52, 19.5, "不一致 → 校正", fontsize=8.5, color=C_LOOP)

# ablation feedback: validate -> LLM layer
arrow(48, 34.5, 53.5, 34.5, color=C_LLM, style="--", lw=1.3)
arrow(53.5, 34.5, 53.5, 55.5, color=C_LLM, style="--", lw=1.3)
ax.text(57.5, 44.5, "A/B/C 消融", fontsize=7.5, color=C_LLM)

# ================= title & legend =================
ax.text(50, 61.8, "gemflow：证据门控的基因组尺度代谢模型工作流",
        ha="center", fontsize=15, fontweight="bold", color="#111111")
ax.text(2, 3.2, "蓝框 = gemflow 步骤（框内为对应命令）；灰片 = 中间产物；"
                "绿框 = LLM 文献层；红虚线 = 证据校正环。",
        ha="left", fontsize=9, color="#555555")

plt.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.01)
out = r"C:\Users\Zhangyuxiang\Desktop\HC1\deepseek-harness\gemflow-skill\docs\figures"
plt.savefig(out + r"\gemflow_framework.svg", facecolor=C_BG)
plt.savefig(out + r"\gemflow_framework.png", dpi=300, facecolor=C_BG)
print("saved svg + png")
