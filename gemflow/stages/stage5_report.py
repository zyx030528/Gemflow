#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 5 — 报告（发表级表格 + 图 + 文档）。

规范（来自项目长期要求，强制）：
  * 图标题用英文（或改存 CSV/TSV）。
  * 每个必需基因逐条列：对应反应 + 为什么致死。
  * 通量给数值，不要 0/1。生长曲线单轴。色盲安全配色（Okabe-Ito）。
本文件是入口骨架，具体出图复用本地 final_community_plots.py / python-pptx。
"""
import json
import os


def build_report(analyze_summary, out_dir):
    """把 Stage 4 结果汇总成 markdown 报告。"""
    md = ["# GEM 分析报告", "", "```json", json.dumps(analyze_summary, ensure_ascii=False, indent=2), "```", ""]
    p = os.path.join(out_dir, "report.md")
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    return p


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="报告生成")
    ap.add_argument("--summary-json", required=True)
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args()
    with open(a.summary_json, "r", encoding="utf-8") as f:
        s = json.load(f)
    print(build_report(s, a.out_dir))
