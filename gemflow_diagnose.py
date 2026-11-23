#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""模型诊断报告（等级划分）——把每个反应按证据强度分到 T1–T7 / EXCLUDE。

这是把「SC1 手动反应分级策略」通用化、自动化后的版本。输入三样东西：
  * run 目录里的 gapseq `*-all-Reactions.tbl`（status/bitscore/pathway.status）
  * 证据 EC 清单（文献 / gold / 注释，可选；不给则用 annotations.tsv 的 EC 当代理）
  * 最终模型 model.xml（可选，做「模型健康度」交叉诊断）

产出：
  * `diagnostic_report.md`  等级分布 + 模型健康度 + 风险清单
  * `reaction_tiers.tsv`    每个反应的 tier 标注（可复用于后续 gap-fill 强制保留）

分级规则（确定性优先级，一个反应只进一个 tier）：
  T1_GOLD         good_blast 且命中证据 EC           —— 序列 + 文献双重证据，最高
  T3_LIT_SUPPORT  bad_blast  且命中证据 EC           —— 文献有、序列弱，需验证
  T5_SPONTANEOUS  spontaneous                          —— 自发反应，无需酶
  T4_PATHWAY      pathway.status ∈ {full,keyenzyme,threshold} —— 通路完整性推断
  T2_STRONG       good_blast 且 bitscore≥150（无证据 EC）—— 强同源
  T6_MODERATE     good_blast 且 80≤bitscore<150（无证据 EC）
  T7_WEAK         bad_blast  且 bitscore≥100（无证据 EC）
  EXCLUDE         其余（no_blast / no_seq_data / bitscore 太低且无证据）
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path


def _read_tbl_rows(path: Path) -> list[dict]:
    """读 gapseq *-all-Reactions.tbl 的数据行（跳过 # 注释行）。"""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    body = [ln for ln in lines if ln.strip() and not ln.startswith("#")]
    if not body:
        return []
    header = body[0].split("\t")
    return [dict(zip(header, ln.split("\t"))) for ln in body[1:]]


def _read_ec_set(path: Path | None) -> set[str]:
    """证据 EC 清单：一行一个 EC，或 TSV 里含 ec 列。"""
    if not path or not path.exists():
        return set()
    out = set()
    with path.open(encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        if reader.fieldnames and ("ec" in reader.fieldnames or "EC" in reader.fieldnames):
            key = "ec" if "ec" in reader.fieldnames else "EC"
            for r in reader:
                for x in str(r.get(key, "")).replace(";", ",").split(","):
                    x = x.strip()
                    if x and x != "-":
                        out.add(x)
        else:
            f.seek(0)
            for ln in f:
                ln = ln.strip()
                if ln and not ln.startswith("#"):
                    out.add(ln.split()[0] if ln.split() else "")
    return out


def _ec_values(v):
    return [x.strip() for x in str(v or "").replace(";", ",").split(",")
            if x.strip() and x.strip() != "-"]


def _annotation_ecs(ann_path: Path) -> set[str]:
    out = set()
    if not ann_path or not ann_path.exists():
        return out
    with ann_path.open(encoding="utf-8", errors="replace", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            for x in _ec_values(r.get("ec", "")):
                out.add(x)
    return out


def _tier(row: dict, evidence_ec: set[str], evidence_label: str) -> str:
    status = (row.get("status") or "").strip()
    try:
        bits = float(row.get("bitscore") or 0)
    except ValueError:
        bits = 0.0
    pw = (row.get("pathway.status") or "").strip()
    has_ev = any(e in evidence_ec for e in _ec_values(row.get("ec", "")))

    if status == "good_blast" and has_ev:
        return "T1_GOLD"
    if status == "bad_blast" and has_ev:
        return "T3_LIT_SUPPORT"
    if status == "spontaneous":
        return "T5_SPONTANEOUS"
    if pw in ("full", "keyenzyme", "threshold"):
        return "T4_PATHWAY"
    if status == "good_blast" and bits >= 150:
        return "T2_STRONG"
    if status == "good_blast" and bits >= 80:
        return "T6_MODERATE"
    if status == "bad_blast" and bits >= 100:
        return "T7_WEAK"
    return "EXCLUDE"


def tier_table(tbl_path: Path, evidence_ec: set[str], out_tsv: Path) -> dict:
    rows = _read_tbl_rows(tbl_path)
    counts: dict[str, int] = {}
    with out_tsv.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["rxn", "name", "ec", "status", "bitscore", "pathway.status", "tier"])
        for r in rows:
            t = _tier(r, evidence_ec, "")
            counts[t] = counts.get(t, 0) + 1
            w.writerow([r.get("rxn", ""), r.get("name", ""), r.get("ec", ""),
                        r.get("status", ""), r.get("bitscore", ""),
                        r.get("pathway.status", ""), t])
    return {"n_total": len(rows), "counts": counts}


def model_health(model_path: Path | None, profile_name: str = "") -> dict | None:
    """最终模型的健康度：反应/基因/无基因(gap-filled)/阻塞反应/生长率。

    profile_name 给定则按 profile 装配培养基（否则用 base_medium，肽发酵等
    专性菌会因无碳源而 growth=0 / 大量阻塞，属误报）。
    """
    if not model_path or not model_path.exists():
        return None
    import cobra
    from gemflow.core import load, base_medium
    m = load(str(model_path))
    if profile_name:
        from gemflow.profiles import load_profile
        from gemflow.core import apply_profile
        m, bio = apply_profile(m, load_profile(profile_name))
        m.objective = bio
    else:
        base_medium(m)
    sol = m.optimize()
    growth = round(float(sol.objective_value), 6) if sol.status == "optimal" else 0.0

    with_gene, no_gene = [], []
    for r in m.reactions:
        if r.id.startswith("EX_") or r.id.startswith("bio"):
            continue
        (with_gene if r.genes else no_gene).append(r.id)

    blocked = []
    try:
        from cobra.flux_analysis import find_blocked_reactions
        for r in find_blocked_reactions(m):
            blocked.append(r.id if hasattr(r, "id") else str(r))
    except Exception:
        pass

    return {
        "n_reactions": len(m.reactions),
        "n_metabolites": len(m.metabolites),
        "n_genes": len(m.genes),
        "n_gene_associated_reactions": len(with_gene),
        "n_no_gene_reactions": len(no_gene),
        "n_blocked": len(blocked),
        "growth_rate": growth,
    }


def build_report(run_dir: Path, evidence_ec_path: Path | None,
                 model_path: Path | None, profile_name: str = "") -> str:
    tbl = sorted(run_dir.glob("*-all-Reactions.tbl"))
    if not tbl:
        return "错误：run 目录里没有 *-all-Reactions.tbl"
    tbl_path = tbl[0]

    evidence_ec = _read_ec_set(evidence_ec_path)
    label = "外部证据 EC（文献/gold）"
    if not evidence_ec:
        ann = run_dir / "annotations.tsv"
        evidence_ec = _annotation_ecs(ann)
        label = f"注释 EC 代理（{ann.name}）" if ann.exists() else "无证据 EC"

    out_tsv = run_dir / "reaction_tiers.tsv"
    t = tier_table(tbl_path, evidence_ec, out_tsv)
    health = model_health(model_path, profile_name)

    total = t["n_total"]
    keep = sum(v for k, v in t["counts"].items() if k.startswith("T"))

    L = []
    L.append("# 模型诊断报告（等级划分）\n")
    L.append(f"- 反应表：`{tbl_path.name}`（共 {total} 条反应记录）")
    L.append(f"- 证据来源：{label}（{len(evidence_ec)} 个 EC）")
    if health:
        L.append(f"- 最终模型：`{Path(model_path).name}`")
    L.append("")

    L.append("## 1. 反应分级分布\n")
    L.append("| 等级 | 含义 | 数量 | 占比 |")
    L.append("|---|---|---|---|")
    order = ["T1_GOLD", "T2_STRONG", "T3_LIT_SUPPORT", "T4_PATHWAY",
             "T5_SPONTANEOUS", "T6_MODERATE", "T7_WEAK", "EXCLUDE"]
    desc = {
        "T1_GOLD": "序列 + 证据双重确认",
        "T2_STRONG": "强同源（bitscore≥150）",
        "T3_LIT_SUPPORT": "证据有、序列弱，需验证",
        "T4_PATHWAY": "通路完整性推断",
        "T5_SPONTANEOUS": "自发反应，无需酶",
        "T6_MODERATE": "中等同源（80≤bitscore<150）",
        "T7_WEAK": "弱同源（bitscore≥100）",
        "EXCLUDE": "无证据 / 同源过弱，建议剔除",
    }
    for k in order:
        n = t["counts"].get(k, 0)
        L.append(f"| {k} | {desc[k]} | {n} | {n / total:.1%} |")
    L.append(f"| **建议保留（T1–T7）** | | **{keep}** | **{keep / total:.1%}** |")
    L.append("")

    if health:
        L.append("## 2. 最终模型健康度\n")
        L.append("| 指标 | 数值 |")
        L.append("|---|---|")
        L.append(f"| 反应数 | {health['n_reactions']} |")
        L.append(f"| 代谢物数 | {health['n_metabolites']} |")
        L.append(f"| 基因数 | {health['n_genes']} |")
        L.append(f"| 有基因关联的反应 | {health['n_gene_associated_reactions']} |")
        L.append(f"| 无基因反应（gap-fill 补入） | {health['n_no_gene_reactions']} |")
        L.append(f"| 阻塞反应（永远无通量） | {health['n_blocked']} |")
        L.append(f"| 生长率 | {health['growth_rate']} |")
        L.append("")

        gap = health["n_no_gene_reactions"]
        n_rxn = health["n_reactions"]
        L.append("## 3. 风险清单\n")
        if n_rxn and gap / n_rxn > 0.3:
            L.append(f"- ⚠️ **无基因反应占比 {gap / n_rxn:.1%}**：gap-fill 补入了大量无序列证据的反应，"
                     "这类反应没有基因→蛋白→反应证据链，是模型可靠性的主要风险。")
        if health["n_blocked"] > 0:
            L.append(f"- ⚠️ **{health['n_blocked']} 个阻塞反应**：永远无法携带通量，"
                     "可能是培养基/边界装配问题，建议用 FVA 或 memote 进一步定位。")
        if keep and total and keep / total < 0.2:
            L.append(f"- ℹ️ 建议保留反应仅 {keep / total:.1%}：gapseq find 检出的大量反应落在 "
                     "EXCLUDE（无证据），说明默认阈值下噪声占多数，可考虑收紧 bitscore。")
        L.append("")

    L.append("## 4. 分级依据\n")
    L.append("分级规则 = gapseq 序列同源证据（status/bitscore）+ 外部证据 EC + 通路完整性。"
             "这对应 GEM 重建协议（Thiele & Pálsson 2010）里的「基因-反应关联置信度评分」思想："
             "有实验/文献证据的反应排高置信层，仅有同源或仅有推断的排低层。\n")
    L.append(f"完整分级表已写到 `{out_tsv.name}`，可复用于 gap-fill 的强制保留清单。")

    (run_dir / "diagnostic_report.md").write_text("\n".join(L), encoding="utf-8")
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser(description="gemflow 模型诊断报告（等级划分）")
    ap.add_argument("--run-dir", required=True, help="gemflow run 目录（含 *-all-Reactions.tbl）")
    ap.add_argument("--evidence-ec", default=None, help="证据 EC 清单（可选；默认用 annotations.tsv 代理）")
    ap.add_argument("--model", default=None, help="最终模型 model.xml（可选，做健康度诊断）")
    ap.add_argument("--profile", default="", help="菌种画像（如 peptide_fermenter），装配正确培养基做健康度")
    a = ap.parse_args()
    report = build_report(Path(a.run_dir), Path(a.evidence_ec) if a.evidence_ec else None,
                          Path(a.model) if a.model else None, a.profile)
    print(report)
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    raise SystemExit(main())
