#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批量 A/B/C 消融：N 个菌，跑三层对比，出汇总表 + 柱状图。

用法：
    python gemflow_batch.py --config batch_config.json

config 格式（organisms 列表，每个菌一份 gold + 一个 run 目录）：
{
  "organisms": [
    {
      "name": "E. coli MG1655",
      "run_id": "ecoli_run",
      "gold": "/path/gold_auxotrophy.tsv",
      "kind": "auxotrophy",
      "species": "Escherichia coli",
      "baseline_model": "",       # 留空 = run 目录里的 model.xml（A 层）
      "curated_model": "",        # 留空 = run 目录里最新 model_curated_*.xml（B 层）
      "curated_c": ""             # 留空 = 不算 C'（应用 facts 后需要先手动 curate）
    }
  ]
}

每层含义：
  A_gapseq            原始 gapseq 草稿模型
  B_deterministic     + 确定性 skill 校正
  C_LLM_facts         LLM 文献 facts 覆盖 + 待修清单（不是准确率）
  C_prime_after_fact_curation   应用 facts 校正后的准确率（需 --curated-c）

产出：
  batch_ablation.tsv   每个菌×每层的 accuracy/f1/mcc
  batch_ablation.png   分组柱状图（每菌 A/B/C' 三根柱）
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from gemflow.commands import ablation as abl
from gemflow.commands import research as res

_METRICS = ("accuracy", "f1", "mcc")


def run_batch(config_path: str, out_dir: str = ".") -> dict:
    cfg = json.loads(Path(config_path).expanduser().read_text(encoding="utf-8"))
    organisms = cfg.get("organisms") or []
    if not organisms:
        raise ValueError("config 里没有 organisms")

    collected = []
    for org in organisms:
        name = org["name"]
        run_id = org["run_id"]
        gold = org["gold"]
        kind = org.get("kind", "auxotrophy")
        species = org.get("species", "")
        print(f"\n{'=' * 50}\n{name} ({run_id})\n{'=' * 50}", flush=True)

        # 1) LLM 文献层（可选：有 species 才跑，且需要 DEEPSEEK key）
        if species:
            try:
                print("[LLM] research ...", flush=True)
                res.research(run_id, species)
                res.verify_citations(run_id)
                res.apply_facts(run_id)
            except Exception as e:
                print(f"  [LLM 层跳过] {type(e).__name__}: {e}", flush=True)

        # 2) A/B/C 消融
        try:
            r = abl.ablation(run_id, kind, gold,
                             baseline_model=org.get("baseline_model", ""),
                             curated_model=org.get("curated_model", ""),
                             curated_c=org.get("curated_c", ""))
        except Exception as e:
            print(f"  [消融失败] {type(e).__name__}: {e}", flush=True)
            continue

        for layer in r.get("layers") or []:
            layer = dict(layer)
            layer["organism"] = name
            collected.append(layer)
            metrics = "  ".join(
                f"{k}={layer.get(k)}" for k in _METRICS if k in layer)
            print(f"  {layer.get('layer')}: {metrics}", flush=True)

    # 汇总表
    out = Path(out_dir).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / "batch_ablation.json"
    json_path.write_text(json.dumps(collected, ensure_ascii=False, indent=2,
                                    default=str), encoding="utf-8")

    # TSV（只留能对齐的层）
    tsv_path = out / "batch_ablation.tsv"
    header = ["organism", "layer", "accuracy", "f1", "mcc", "facts_applied",
              "covered", "already_correct", "fix_targets"]
    with tsv_path.open("w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(header) + "\n")
        for r in collected:
            fh.write("\t".join(str(r.get(k, "")) for k in header) + "\n")

    # 柱状图（A / B / C' 三根柱，只画有 accuracy 的层）
    _plot(collected, out / "batch_ablation.png")

    print(f"\n产出：{json_path}  /  {tsv_path}  /  {out / 'batch_ablation.png'}")
    return {"n_organisms": len(organisms), "n_layers": len(collected)}


def _plot(collected, png_path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    # 只保留有 accuracy 的层（A/B/C'）
    acc = [r for r in collected if r.get("accuracy") is not None]
    if not acc:
        return
    orgs = sorted({r["organism"] for r in acc})
    layers = ["A_gapseq", "B_deterministic", "C_prime_after_fact_curation"]
    colors = {"A_gapseq": "#7F8C8D", "B_deterministic": "#2B5C8A",
              "C_prime_after_fact_curation": "#1E8449"}

    fig, ax = plt.subplots(figsize=(max(6, len(orgs) * 1.6), 4.6))
    import numpy as np
    x = np.arange(len(orgs))
    width = 0.25
    for i, layer in enumerate(layers):
        vals = []
        for o in orgs:
            row = next((r for r in acc
                        if r["organism"] == o and r["layer"] == layer), None)
            vals.append(row["accuracy"] if row else 0)
        ax.bar(x + (i - 1) * width, vals, width, label=layer,
               color=colors[layer])
    ax.set_xticks(x)
    ax.set_xticklabels(orgs, fontsize=8)
    ax.set_ylabel("accuracy")
    ax.set_ylim(0, 1.05)
    ax.set_title("A/B/C 三层消融准确率")
    ax.legend(fontsize=8)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(png_path, dpi=150, facecolor="#FFFFFF")
    plt.close(fig)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="批量 A/B/C 消融")
    ap.add_argument("--config", required=True)
    ap.add_argument("--out-dir", default=".")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    run_batch(a.config, a.out_dir)
