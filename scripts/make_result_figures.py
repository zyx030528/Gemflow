#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Visualize gemflow downstream results from a run directory.

Reads ablation.json / validation_*.json / analysis/memote.json and writes
PNG figures (matplotlib Agg, no display needed).

usage:
  python make_result_figures.py RUN_DIR [--out OUT_DIR] [--kinds substrate,auxotrophy]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

GREEN, RED, GREY, AMBER = "#2E7D32", "#C62828", "#455A64", "#F9A825"


def load(run_dir: Path) -> dict:
    data = {}
    for name in ("ablation.json", "validation_substrate.json",
                 "validation_auxotrophy.json"):
        p = run_dir / name
        if p.exists():
            data[name] = json.loads(p.read_text(encoding="utf-8"))
    mp = run_dir / "analysis" / "memote.json"
    if mp.exists():
        data["memote.json"] = json.loads(mp.read_text(encoding="utf-8"))
    return data


def fig_ablation(data, out: Path):
    layers = data["ablation.json"]["layers"]
    names = [l["layer"] for l in layers]
    acc = [l.get("accuracy") or 0 for l in layers]
    f1 = [l.get("f1") or 0 for l in layers]
    mcc = [l.get("mcc") or 0 for l in layers]
    x = range(len(names))
    fig, ax = plt.subplots(figsize=(7, 4))
    w = 0.25
    ax.bar([i - w for i in x], acc, w, label="accuracy")
    ax.bar(list(x), f1, w, label="F1")
    ax.bar([i + w for i in x], mcc, w, label="MCC")
    ax.set_xticks(list(x))
    ax.set_xticklabels(names, rotation=10, fontsize=9)
    ax.set_ylim(0, 1.05)
    ax.legend()
    ax.set_title("A/B/C ablation (accuracy / F1 / MCC)")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(out, dpi=150, facecolor="white")
    plt.close(fig)
    print("  ->", out)


def fig_validate(data, kind, out: Path):
    v = data[f"validation_{kind}.json"]
    tp, fp, tn, fn = v["TP"], v["FP"], v["TN"], v["FN"]
    fig, axes = plt.subplots(1, 2, figsize=(10, 4))
    ax = axes[0]
    bars = ax.bar(["TP", "FP", "TN", "FN"], [tp, fp, tn, fn],
                  color=[GREEN, RED, GREY, AMBER])
    for b, val in zip(bars, [tp, fp, tn, fn]):
        ax.text(b.get_x() + b.get_width() / 2, val + 0.3, str(val),
                ha="center", fontsize=10)
    ax.set_title(f"{kind} confusion matrix (n={v['n']})")
    ax.spines[["top", "right"]].set_visible(False)

    tx = axes[1]
    tx.axis("off")
    lines = [
        f"accuracy   = {v['accuracy']:.3f}",
        f"precision  = {v.get('precision') or 0:.3f}",
        f"recall     = {v.get('recall') or 0:.3f}",
        f"MCC        = {v.get('mcc') or 0:.3f}",
    ]
    for i, ln in enumerate(lines):
        tx.text(0.05, 0.8 - i * 0.12, ln, fontsize=13, family="monospace")
    fig.tight_layout()
    fig.savefig(out, dpi=150, facecolor="white")
    plt.close(fig)
    print("  ->", out)

    # per-condition strip: expected vs predicted
    details = v.get("details") or []
    if not details:
        return
    n = len(details)
    fig, ax = plt.subplots(figsize=(max(8, n * 0.16), 2.4))
    names = [d["condition"].replace("cpd", "") for d in details]
    for row, key in enumerate(("expected", "predicted")):
        for i, d in enumerate(details):
            val = bool(d[key])
            ax.add_patch(plt.Rectangle((i, row), 1, 1,
                                       facecolor=GREEN if val else "#ECEFF1",
                                       edgecolor="white"))
    ax.set_xlim(0, n)
    ax.set_ylim(0, 2)
    ax.set_yticks([0.5, 1.5])
    ax.set_yticklabels(["predicted", "expected"])
    ax.set_xticks([i + 0.5 for i in range(n)])
    ax.set_xticklabels(names, rotation=90, fontsize=6)
    ax.set_title(f"{kind}: per-condition expected vs predicted "
                 "(green = grows/present)")
    fig.tight_layout()
    out2 = out.with_name(out.stem + "_grid.png")
    fig.savefig(out2, dpi=150, facecolor="white")
    plt.close(fig)
    print("  ->", out2)


def _find_tests(obj):
    """Locate a list of memote test dicts anywhere in the JSON tree."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "tests" and isinstance(v, list) and v \
                    and isinstance(v[0], dict) and "metric" in v[0]:
                return v
            r = _find_tests(v)
            if r:
                return r
    elif isinstance(obj, list):
        if obj and isinstance(obj[0], dict) and "metric" in obj[0]:
            return obj
        for it in obj:
            r = _find_tests(it)
            if r:
                return r
    return None


def _find_score(obj):
    if isinstance(obj, dict):
        s = obj.get("score")
        if isinstance(s, (int, float)):
            return s
        for v in obj.values():
            r = _find_score(v)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for it in obj:
            r = _find_score(it)
            if r is not None:
                return r
    return None


def fig_memote(data, out: Path):
    d = data["memote.json"]
    tests = _find_tests(d)
    if not tests:
        print("  (no memote tests)")
        return
    score = _find_score(d)
    fig, ax = plt.subplots(figsize=(8, 6))
    pairs = sorted(((t.get("metric") or 0, t.get("title", t.get("name", "")))
                    for t in tests), reverse=True)
    vals = [p[0] for p in pairs[:20]]
    names = [p[1][:42] for p in pairs[:20]]
    ax.barh(range(len(vals)), vals, color=GREEN)
    ax.set_yticks(range(len(vals)))
    ax.set_yticklabels(names, fontsize=7)
    ax.set_xlabel("metric (fraction passed)")
    ax.set_xlim(0, 1)
    ax.set_title(f"MEMOTE top tests"
                 f"{' (score %.2f)' % score if score is not None else ''}")
    ax.invert_yaxis()
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(out, dpi=150, facecolor="white")
    plt.close(fig)
    print("  ->", out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--out", default="")
    ap.add_argument("--kinds", default="substrate,auxotrophy")
    a = ap.parse_args()
    d = Path(a.run_dir).expanduser()
    out = Path(a.out).expanduser() if a.out else d / "figures"
    out.mkdir(parents=True, exist_ok=True)

    data = load(d)
    if not data:
        print("no result JSONs found in", d)
        return 1

    if "ablation.json" in data:
        fig_ablation(data, out / "ablation.png")
    for kind in [k.strip() for k in a.kinds.split(",") if k.strip()]:
        key = f"validation_{kind}.json"
        if key in data:
            fig_validate(data, kind, out / f"validation_{kind}.png")
    if "memote.json" in data:
        fig_memote(data, out / "memote.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
