#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow prepare-struct（Phase 1）—— ESMFold 结构救援候选。

只对"序列注释失败"的暗基因（annotations.tsv 里 KO 和 EC 都为空）做 ESMFold
折叠，记录结构置信度 pLDDT。这一步不判同源（Phase 2 用 Foldseek 才判 tm_score），
只回答一个问题：有多少暗基因能折叠出高置信结构、值得做结构同源检索。

用法：
  gemflow prepare-struct RUN_ID [--max-genes 100] [--max-len 400]
输出：runs/<id>/evidence/struct_evidence.tsv + struct/*.pdb
"""
from __future__ import annotations

import csv
import time
import urllib.request
from pathlib import Path

ESMFOLD_URL = "https://api.esmatlas.com/foldSequence/v1/pdb/"


def _run_dir(run_id: str) -> Path:
    from gemflow.core import workflow as w
    return w._run_dir(run_id)


def _load_fasta(path: Path) -> dict[str, str]:
    seqs, cur = {}, ""
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith(">"):
            if cur:
                seqs[cur_id] = cur
            cur_id = line[1:].split()[0]      # 第一个 token 是 gene ID
            cur = ""
        else:
            cur += line.strip()
    if cur:
        seqs[cur_id] = cur
    return seqs


def _dark_genes(ann: Path) -> list[str]:
    out = []
    with ann.open(encoding="utf-8-sig", errors="replace") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            ko = (row.get("ko") or "").strip()
            ec = (row.get("ec") or "").strip()
            if not ko and not ec:
                g = (row.get("gene") or "").strip()
                if g:
                    out.append(g)
    return out


def _esmfold(seq: str, timeout: int = 120) -> str:
    req = urllib.request.Request(
        ESMOLD_URL, data=seq.encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode()


def _mean_plddt(pdb_text: str) -> float:
    vals = []
    for line in pdb_text.splitlines():
        if line.startswith("ATOM") or line.startswith("HETATM"):
            parts = line.split()
            if len(parts) > 10:
                try:
                    vals.append(float(parts[10]))
                except ValueError:
                    pass
    return round(sum(vals) / len(vals), 2) if vals else 0.0


def prepare_struct(run_id: str, max_genes: int = 100,
                   max_len: int = 400) -> dict:
    d = _run_dir(run_id)
    ann, faa = d / "annotations.tsv", d / "proteins.faa"
    if not ann.exists():
        raise FileNotFoundError(f"annotations.tsv missing: {ann}")
    if not faa.exists():
        raise FileNotFoundError(f"proteins.faa missing: {faa}")

    dark = _dark_genes(ann)
    seqs = _load_fasta(faa)

    ev = d / "evidence"
    sdir = ev / "struct"
    sdir.mkdir(parents=True, exist_ok=True)

    rows, n_folded, n_long = [], 0, 0
    for gene in dark[:max_genes]:
        seq = seqs.get(gene)
        if not seq:
            continue
        if len(seq) > max_len:
            n_long += 1
            continue
        try:
            pdb = _esmfold(seq)
        except Exception as e:
            rows.append((gene, len(seq), -1, "", f"fold_fail:{type(e).__name__}"))
            continue
        plddt = _mean_plddt(pdb)
        pdb_path = sdir / f"{gene}.pdb"
        pdb_path.write_text(pdb, encoding="utf-8")
        rows.append((gene, len(seq), plddt, pdb_path.name, "folded"))
        n_folded += 1
        time.sleep(0.2)                      # 温和限速，避免触发 API 限流

    out_tsv = ev / "struct_evidence.tsv"
    with out_tsv.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["gene", "length", "plddt_mean", "pdb", "status"])
        w.writerows(rows)

    n_high = sum(1 for r in rows if isinstance(r[2], float) and r[2] >= 70)
    return {"run_id": run_id,
            "n_dark_genes": len(dark),
            "n_folded": n_folded,
            "n_skipped_long": n_long,
            "n_high_confidence_plddt70": n_high,
            "report": str(out_tsv),
            "next_step": ("Phase 2：foldseek 检索判 tm_score（需先下 PDB100 库）"
                          if n_folded else "无暗基因或全部过长")}
