#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow prepare-annot-id — ①c 数据库交叉：ModelSEED → BiGG/KEGG/MetaNetX/ChEBI。

用 MetaNetX 的 chem_xref.tsv / reac_xref.tsv（本地文件，无网络），
把模型每个 cpd/rxn 的跨库 ID 写进 SBML <annotation>（只改注释，零风险）。

索引：首次跑构建 mnx<->xref 双向索引并 pickle 缓存（~3.9M 行，1-2 分钟），
之后秒级加载。

用法：
  gemflow prepare-annot-id RUN_ID [--apply 1] [--xref-dir ~/gemflow-data/metanetx]
"""
from __future__ import annotations

import csv
import pickle
import time
from pathlib import Path

import cobra

SEED_CMP = "seed.compound:"
SEED_RXN = "seed.reaction:"
TARGETS_CMP = [("bigg:", "bigg.metabolite"), ("kegg:", "kegg.compound"),
               ("chebi:", "chebi")]
TARGETS_RXN = [("bigg:", "bigg.reaction"), ("kegg:", "kegg.reaction"),
               ("rhea:", "rhea")]


def _run_dir(run_id: str) -> Path:
    from gemflow.core import workflow as w
    return w._run_dir(run_id)


def build_index(xref_dir: Path) -> tuple[dict, dict]:
    """返回 (xref_to_mnx, mnx_to_xrefs)，并缓存到 xref_index.pkl。"""
    cache = xref_dir / "xref_index.pkl"
    if cache.exists():
        x2m, m2x = pickle.load(open(cache, "rb"))
        return x2m, m2x

    x2m, m2x = {}, {}
    for fn in ("chem_xref.tsv", "reac_xref.tsv"):
        p = xref_dir / fn
        if not p.exists():
            continue
        with p.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("#"):
                    continue
                parts = line.rstrip("\n").split("\t")
                if len(parts) < 2:
                    continue
                xref, mnx = parts[0], parts[1]
                x2m[xref] = mnx
                m2x.setdefault(mnx, []).append(xref)
    pickle.dump((x2m, m2x), open(cache, "wb"))
    return x2m, m2x


def _lookup(seed_id, x2m, m2x, targets):
    mnx = x2m.get(seed_id)
    if not mnx:
        return None, {}
    out = {}
    for prefix, key in targets:
        vals = [x[len(prefix):] for x in m2x.get(mnx, [])
                if x.startswith(prefix)]
        if vals:
            out[key] = vals
    return mnx, out


def _set_annotation(obj, k, vals):
    """把跨库 ID 写进 annotation，兼容字符串/列表/缺失三种情况。"""
    cur = obj.annotation.get(k)
    if cur is None:
        cur = []
    elif isinstance(cur, str):
        cur = [cur]
    else:
        cur = list(cur)
    for v in vals:
        if v not in cur:
            cur.append(v)
    obj.annotation[k] = cur


def prepare_annot_id(run_id: str, model: str = "", apply: bool = False,
                     xref_dir: str = "") -> dict:
    d = _run_dir(run_id)
    mp = Path(model).expanduser() if model else d / "model.xml"
    xdir = Path(xref_dir).expanduser() if xref_dir \
        else Path("~/gemflow-data/metanetx").expanduser()

    x2m, m2x = build_index(xdir)
    m = cobra.io.read_sbml_model(str(mp))

    rows = []
    n_cmp_ok, n_rxn_ok = 0, 0
    for met in m.metabolites:
        base = met.id.split("_")[0]
        if not base.startswith("cpd"):
            continue
        mnx, ann = _lookup(SEED_CMP + base, x2m, m2x, TARGETS_CMP)
        if not mnx:
            continue
        n_cmp_ok += 1
        ann["metanetx.chemical"] = [mnx]
        rows.append(["metabolite", met.id, mnx,
                     ";".join(f"{k}:{','.join(v)}" for k, v in ann.items())])
        if apply:
            for k, v in ann.items():
                _set_annotation(met, k, v)

    for rxn in m.reactions:
        base = rxn.id.split("_")[0]
        if not base.startswith("rxn"):
            continue
        mnx, ann = _lookup(SEED_RXN + base, x2m, m2x, TARGETS_RXN)
        if not mnx:
            continue
        n_rxn_ok += 1
        ann["metanetx.reaction"] = [mnx]
        rows.append(["reaction", rxn.id, mnx,
                     ";".join(f"{k}:{','.join(v)}" for k, v in ann.items())])
        if apply:
            for k, v in ann.items():
                _set_annotation(rxn, k, v)

    ev = d / "evidence"
    ev.mkdir(exist_ok=True)
    out_tsv = ev / "annot_evidence.tsv"
    with out_tsv.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["entity_type", "id", "metanetx", "crossrefs"])
        w.writerows(rows)

    out_model = ""
    if apply:
        out_model = str(d / "model_annotated.xml")
        cobra.io.write_sbml_model(m, out_model)

    (d / "curation_log.md").open("a", encoding="utf-8").write(
        f"\n## {time.strftime('%Y-%m-%d %H:%M:%S')} — R15_annotation_crossref\n"
        f"- action: `prepare_annot_id`\n- target: `{mp.name}`\n"
        f"- evidence: MetaNetX MNXref 4.5 (chem_xref/reac_xref)\n"
        f"- result: {n_cmp_ok} metabolites, {n_rxn_ok} reactions annotated\n")

    return {"run_id": run_id,
            "metabolites_mapped": n_cmp_ok,
            "reactions_mapped": n_rxn_ok,
            "report": str(out_tsv),
            "model_annotated": out_model or None,
            "next_step": ("gemflow prepare-annot-id --apply 1 写入 model_annotated.xml"
                          if not apply else "注释已写入")}
