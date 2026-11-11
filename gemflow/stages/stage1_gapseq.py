#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 1 — gapseq 自动重建（任意基因组，细菌/古菌通吃）。

gapseq 2.0 用 `doall` 一键（内部依次跑 find → find-transport → draft → medium → fill）。
产出：
  <id>.xml(.gz)  filled SBML（本 stage 的最终交付，解压后给 gemflow 读）
  <id>.RDS       补洞后的模型（R 对象）
  <id>-draft.RDS / *-all-Pathways.tbl 等中间件（2.0 不再产出 rxnWeights/rxnXgenes）

基因预测（Prodigal）由 gapseq 内部调用；域（细菌/古菌）由 gapseq 自动探测。2.0 的
doall 不再接受 -t / -K / 位置参数域，只能用 -A 选比对算法、-m 给自定义培养基。

本模块假设 gapseq 已在 PATH（Linux/服务器部署）。
"""
import os
import subprocess
import glob


def run_gapseq(genome, out_dir, domain="auto", threads=8, gapseq_bin="gapseq",
               algorithm="", media_file=""):
    """跑 gapseq doall（2.0），返回产出的 filled SBML 路径。

    genome: .fna（核苷酸，gapseq 内部做基因预测）或 .faa（已预测蛋白）路径。
    domain/threads：2.0 的 doall 不再接受这些参数（gapseq 自动探测域 + 自动线程），
                   保留仅为向后兼容。
    algorithm: -A blast|diamond|mmseqs2（空=默认 blast）。
    media_file: -m 自定义培养基 csv（空=自动预测）。
    """
    os.makedirs(out_dir, exist_ok=True)
    cmd = [gapseq_bin, "doall"]
    if algorithm:
        cmd += ["-A", algorithm]
    if media_file:
        cmd += ["-m", media_file]
    cmd.append(genome)
    print("  $ " + " ".join(cmd))
    subprocess.run(cmd, check=True, cwd=out_dir)

    # filled SBML = <id>.xml(.gz)（draft 写 <id>-draft...，fill 后是不带 -draft 的）
    cands = (glob.glob(os.path.join(out_dir, "*.xml.gz"))
             + glob.glob(os.path.join(out_dir, "*.xml")))
    filled = [p for p in cands if "-draft" not in os.path.basename(p)]
    if filled:
        return filled[0]
    return cands[0] if cands else None


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="gapseq 自动重建（doall 一键）")
    ap.add_argument("genome")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--domain", default="auto", choices=["auto", "Bacteria", "Archaea"])
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--gapseq-bin", default="gapseq")
    a = ap.parse_args()
    filled = run_gapseq(a.genome, a.out_dir, a.domain, a.threads,
                        gapseq_bin=a.gapseq_bin)
    print("filled SBML:", filled)
