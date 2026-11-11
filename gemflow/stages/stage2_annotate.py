#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 2 — 注释富集 + 合并。

KOfam 已内置于 gapseq（不需要单独跑）。这里补 eggNOG + InterProScan 6，
产出统一注释表 locus_tag → KO / COG / GO / Pfam / InterPro / function。

InterProScan 6 = Nextflow 工作流（不再是 v5 的 ``interproscan.sh``）。
调用约定（重要，v5 用户易踩）：
  * Nextflow 选项用单横线 ``-r/-profile``，InterProScan 参数用双横线
    ``--input/--formats/--outdir/--datadir``。
  * 输入蛋白 FASTA 不得含 ``*`` 终止符（v6 直接报错），本模块先 strip。

快速通道：对「已知序列 / 少量序列」，优先用 InterPro MCP 的
``matchSequences``（查 UniParc 预计算注释，秒回、无需本地计算）；
对**新基因组从头注释**（de novo，序列不在 UniParc），必须跑本地
InterProScan 6 或 Job Dispatcher（``analyzeSequence``，异步）。
"""
import os
import subprocess


def strip_stops(faa, out_faa=None):
    """InterProScan 6 拒绝含 ``*`` 终止符的蛋白 FASTA，复制一份去掉 ``*``。"""
    if out_faa is None:
        out_faa = faa.rsplit(".", 1)[0] + ".clean.faa"
    with open(faa) as src, open(out_faa, "w") as dst:
        for line in src:
            dst.write(line if line.startswith(">") else line.replace("*", ""))
    return out_faa


def run_eggnog(faa, out_dir, eggnog_bin="emapper.py"):
    """eggNOG-mapper 注释 → 输出 {faa}_eggnog.tsv。"""
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, os.path.basename(faa).rsplit(".", 1)[0] + "_eggnog.tsv")
    subprocess.run([eggnog_bin, "-i", faa, "-o", out, "--cpu", "8"], check=True)
    return out


def run_interproscan6(faa, out_dir, *, nextflow_bin="nextflow",
                      workflow="ebi-pf-team/interproscan6",
                      version="6.0.2.2", interpro_version="110.0",
                      formats=("TSV", "GFF3"), datadir=None,
                      profile="docker,local", extra_nf=(), extra_params=()):
    """InterProScan 6（Nextflow）注释，返回 TSV 路径。

    ``--formats`` 至少含 TSV（下游 merge 用）；``datadir`` 指向本地 InterPro
    数据目录（提前解压好，否则首跑会现场下载）。
    """
    os.makedirs(out_dir, exist_ok=True)
    clean_faa = strip_stops(faa)
    stem = os.path.splitext(os.path.basename(faa))[0]

    cmd = [nextflow_bin, "run", workflow,
           "-r", version, "-profile", profile,
           "--input", clean_faa,
           "--outdir", out_dir,
           "--outprefix", stem,
           "--formats", ",".join(formats),
           "--interpro", interpro_version]
    if datadir:
        cmd += ["--datadir", datadir]
    cmd += list(extra_nf) + list(extra_params)

    print("  $ " + " ".join(cmd))
    subprocess.run(cmd, check=True)
    return os.path.join(out_dir, stem + ".tsv")


def merge_annotations(gapseq_reactions_tbl, eggnog_tsv, ipr_tsv, out_tsv):
    """合并三份注释成统一表。gapseq Reactions.tbl 是主体，eggNOG/IPR 补列。

    最简实现：以 gapseq 的 locus_tag 为索引，左连 eggNOG(COG/GO/KO) 与
    IPR(Pfam/InterPro)。具体列名以各自工具输出为准，这里留一个可读的骨架。
    """
    # TODO: 按实际输出格式对齐列名；此处写出表头与合并约定，部署时按需填列。
    header = ["locus_tag", "gene_name", "ko", "cog", "go", "pfam",
              "interpro", "function", "source"]
    with open(out_tsv, "w", encoding="utf-8") as f:
        f.write("\t".join(header) + "\n")
    # 真实合并逻辑见部署脚本；此处仅为入口。
    return out_tsv


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="注释富集（eggNOG + InterProScan 6）")
    ap.add_argument("faa")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--datadir", default=None, help="本地 InterPro 数据目录")
    ap.add_argument("--formats", default="TSV,GFF3")
    ap.add_argument("--goterms", action="store_true")
    ap.add_argument("--pathways", action="store_true")
    ap.add_argument("--version", default="6.0.2.2")
    ap.add_argument("--interpro", default="110.0")
    a = ap.parse_args()

    egg = run_eggnog(a.faa, a.out_dir)
    extra = []
    if a.goterms:
        extra.append("--goterms")
    if a.pathways:
        extra.append("--pathways")
    ipr = run_interproscan6(a.faa, a.out_dir,
                            formats=tuple(a.formats.split(",")),
                            datadir=a.datadir,
                            version=a.version,
                            interpro_version=a.interpro,
                            extra_params=extra)
    print("eggNOG:", egg)
    print("InterProScan6 TSV:", ipr)
