#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow CLI — 统一入口，菌种无关、机器无关。

    gemflow build  genome.fna --medium my_medium.csv --backend docker
    gemflow analyze model.xml peptide_fermenter --out-dir report
    gemflow identify genome.fna --domain-hint archaea
    gemflow community sc1.xml mc3.xml --profile peptide_fermenter,methanogen_h2 --medium '{"cpd11617":[-10,0]}'

去掉硬编码：gapseq 跑在哪个后端（docker/local/wsl）由 --backend / GEMFLOW_GAPSEQ_BACKEND 决定，
默认 auto 探测；见 gemflow.backends。
"""
import argparse
import json
import os
import sys


def _cmd_build(a):
    from gemflow.backends import gapseq_steps, run_steps
    genome = a.genome
    base = os.path.basename(genome)
    for ext in (".fna", ".faa", ".fna.gz", ".faa.gz"):
        if base.endswith(ext):
            base = base[: -len(ext)]
            break
    steps = gapseq_steps(
        genome, base,
        pathways=a.pathways, bitscore=a.bitscore, domain=a.domain,
        threads=a.threads, media_file=a.medium, biomass=a.biomass,
        upper=a.upper, lower=a.lower, fill_bitscore=a.fill_bitscore,
        algorithm=a.algorithm,
    )
    print("[gemflow] 后端=%s，共 %d 步" % (a.backend or "auto", len(steps)), flush=True)

    def _cb(cmd, rc, out):
        print("[%s] %s" % ("OK" if rc == 0 else "FAIL", cmd.split(" ")[1]
                           if " " in cmd else cmd), flush=True)
        if rc != 0:
            print(out[-2000:], flush=True)

    res = run_steps(steps, backend=a.backend, workdir=a.out_dir, on_output=_cb)
    n_ok = sum(1 for _, rc in res if rc == 0)
    print("[gemflow] %d/%d 步成功" % (n_ok, len(res)), flush=True)
    return 0 if n_ok == len(res) else 1


def _cmd_analyze(a):
    from gemflow.stages.stage4_analyze import analyze
    analyze(a.model, a.profile, a.out_dir)
    return 0


def _cmd_identify(a):
    from gemflow.identify import identify_organism
    r = identify_organism(genome_fna=a.genome_fna, domain_hint=a.domain_hint or "")
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0


def _cmd_community(a):
    import cobra
    from gemflow.core import load
    from gemflow.profiles import load_profile
    from gemflow.community import build_community, growth, crossfeed

    models = [load(p) for p in a.models]
    profiles = (a.profile.split(",") if a.profile else [])
    if profiles:
        if len(profiles) == 1:
            profiles = profiles * len(models)
        if len(profiles) != len(models):
            print("错误：--profile 数量必须 = 1 或 = 模型数量", file=sys.stderr)
            return 2
        from gemflow.core import apply_profile
        models = [apply_profile(m, load_profile(p))[0]
                  for m, p in zip(models, profiles)]

    medium = json.loads(a.medium) if a.medium else None
    comm, info = build_community(models, medium=medium)

    sol = growth(comm)
    print("群落生长状态:", sol.status, "目标值:", round(sol.objective_value, 6))
    print("各菌生长率:", {b: round(sol.fluxes.get(b, 0.0), 6) for b in info["biomass"]})
    feeds = crossfeed(comm, sol)
    print("\n交叉喂养代谢物 (%d):" % len(feeds))
    for f in feeds:
        exps = ", ".join("%s(+%.3g)" % (r, v) for r, v in f["exported_by"])
        imps = ", ".join("%s(%.3g)" % (r, v) for r, v in f["imported_by"])
        print("  %s: 排出[%s] 摄取[%s] 净%.3g" % (f["metabolite"], exps, imps, f["net"]))

    out = os.path.join(a.out_dir, "community.xml")
    cobra.io.write_sbml_model(comm, out)
    print("\n群落模型已写:", out)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gemflow",
                                 description="通用 GEM 重建/分析/群落（菌种无关、机器无关）")
    ap.add_argument("--version", action="version", version="gemflow 0.1.0")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="gapseq 建模型（5 步，可调）")
    b.add_argument("genome")
    b.add_argument("--domain", default="auto", help="auto|Bacteria|Archaea")
    b.add_argument("--bitscore", type=int, default=200)
    b.add_argument("--pathways", default="all")
    b.add_argument("--threads", type=int, default=0)
    b.add_argument("--medium", default="", help="自定义培养基 csv；空=自动预测")
    b.add_argument("--biomass", default="auto",
                   help="draft 的 -b biomass 类型：auto|pos|neg|archaea")
    b.add_argument("--upper", type=int, default=200)
    b.add_argument("--lower", type=int, default=100)
    b.add_argument("--fill-bitscore", type=int, default=50,
                   help="fill 的 -b bcore（gapseq 2.0 默认 50）")
    b.add_argument("--algorithm", default="",
                   help="gapseq 2.0+ 比对算法：blast|diamond|mmseqs2（空=默认）")
    b.add_argument("--out-dir", default=".")
    b.add_argument("--backend", default=None, help="docker|local|wsl|auto")
    b.set_defaults(func=_cmd_build)

    an = sub.add_parser("analyze", help="下游分析（底物/营养缺陷/FVA/敲除/热力学）")
    an.add_argument("model")
    an.add_argument("profile")
    an.add_argument("--out-dir", default=".")
    an.set_defaults(func=_cmd_analyze)

    i = sub.add_parser("identify", help="识别域 + 生活型 → 建议 profile")
    i.add_argument("genome_fna")
    i.add_argument("--domain-hint", default="")
    i.set_defaults(func=_cmd_identify)

    c = sub.add_parser("community", help="多菌群落模型 + 交叉喂养")
    c.add_argument("models", nargs="+")
    c.add_argument("--profile", default=None, help="逗号分隔；1 个=全用，或逐模型")
    c.add_argument("--medium", default="", help="JSON：{\"cpd11617\":[-10,0]}")
    c.add_argument("--out-dir", default=".")
    c.set_defaults(func=_cmd_community)

    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
