#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""backends.py — 可插拔的 gapseq 执行后端，去除机器硬编码。

目标：随便谁的电脑，只要能跑 gapseq（Docker / 本机 conda / WSL），gemflow 就能用。
选择优先级：参数 --backend > 环境变量 GEMFLOW_GAPSEQ_BACKEND > auto 自动探测。

后端：
  docker  通用（推荐）——任何人 clone + docker build 即可，不依赖本机环境
  local   Linux 上 gapseq 已在 PATH
  wsl     Windows + WSL（向后兼容；激活命令用 GEMFLOW_WSL_ACTIVATE 配置，不硬编码路径）

这里也承载 gapseq 2.0 的五步链路（find → find-transport → draft → medium → fill），
供 CLI / 运行器复用，保证和 gapseq 行为一致。
"""
import os
import shlex
import shutil
import subprocess


# ---------------------------------------------------------------------------
# gapseq 2.0 五步链路（逐 flag 可调，替代 doall 便于断点续跑/调参）
# ---------------------------------------------------------------------------
def gapseq_steps(genome, base, *, pathways="all", bitscore=200, domain="auto",
                 threads=0, media_file="", biomass="auto",
                 upper=200, lower=100, fill_bitscore=50, algorithm="",
                 pathway_db="all"):
    """返回 list[str]，每条是相对 workdir 可独立执行的 shell 命令（gapseq 2.0 语法）。

    media_file 为空 = 自动预测 <base>-medium.csv；给了自定义培养基 = fill 的 -n 用它
    （这就是「上传培养基 vs 预测」）。
    biomass   = draft 的 -b（biomass 类型：auto|pos|neg|archaea 或自定义 biomass 反应）。
    algorithm = find 的 -A 比对算法（blast|diamond|mmseqs2；空=默认 blast）。
    threads   = find 的 -K 线程数（0=gapseq 自动探测）。find-transport 在 2.0 只文档化 -b。
    """
    th = " -K %d" % threads if threads else ""
    alg = " -A %s" % algorithm if algorithm else ""
    steps = [
        # ① 同源搜索找酶（最慢；2.0 的 -p -b -t -K -A 全部有效）
        "gapseq find -p %s -b %s -t %s%s%s -l %s %s"
        % (shlex.quote(pathways), bitscore, domain, th, alg,
           shlex.quote(pathway_db), shlex.quote(genome)),
        # ② 转运蛋白搜索（2.0 只文档化 -b；线程/算法交给 gapseq 自动）
        "gapseq find-transport -b %s %s" % (bitscore, shlex.quote(genome)),
        # ③ 组装 draft 模型（2.0 去掉 -c <genome>；-b 现在是 biomass 类型）
        ("gapseq draft -r %s-all-Reactions.tbl -t %s-Transporter.tbl "
         "-u %s -l %s -p %s-all-Pathways.tbl -b %s")
        % (base, base, upper, lower, base, biomass),
        # ④ 培养基优化（预测 <base>-medium.csv；2.0 不变）
        "gapseq medium -m %s-draft.RDS -p %s-all-Pathways.tbl" % (base, base),
        # ⑤ 补洞 gap-fill（2.0 去掉 -c rxnWeights / -g rxnXgenes；-b 现在是 bcore）
        "gapseq fill -m %s-draft.RDS -n %s -b %s"
        % (base, shlex.quote(media_file or (base + "-medium.csv")), fill_bitscore),
    ]
    return steps


# ---------------------------------------------------------------------------
# 后端探测与执行
# ---------------------------------------------------------------------------
def detect_backend():
    """auto 探测：docker 优先（最普适）> 本机 gapseq > wsl。"""
    if shutil.which("docker"):
        return "docker"
    if shutil.which("gapseq"):
        return "local"
    if shutil.which("wsl.exe") or shutil.which("wsl"):
        return "wsl"
    raise RuntimeError(
        "找不到可用的 gapseq 后端。请三选一：装 Docker（推荐）、本机 PATH 装 gapseq，"
        "或设置环境变量 GEMFLOW_GAPSEQ_BACKEND=docker|local|wsl")


def _run_local(cmd, workdir):
    return subprocess.run(cmd, shell=True, cwd=workdir,
                          capture_output=True, text=True)


def _run_docker(cmd, workdir, image=None):
    image = image or os.environ.get("GEMFLOW_DOCKER_IMAGE", "gemflow/gapseq:latest")
    full = ('docker run --rm -v "%s":/work -w /work %s bash -lc %s'
            % (os.path.abspath(workdir), shlex.quote(image),
               shlex.quote("cd /work && " + cmd)))
    return subprocess.run(full, shell=True, capture_output=True, text=True)


def _wsl_path(win_path):
    p = os.path.abspath(win_path)
    drive, rest = os.path.splitdrive(p)
    return "/mnt/" + drive[0].lower() + rest.replace("\\", "/")


def _run_wsl(cmd, workdir, distro=None):
    distro = distro or os.environ.get("GEMFLOW_WSL_DISTRO", "Ubuntu")
    # 激活命令不硬编码：若 gapseq 不在 WSL 默认 PATH，用 GEMFLOW_WSL_ACTIVATE 配
    activate = os.environ.get("GEMFLOW_WSL_ACTIVATE", "")
    inner = ("%s && cd %s && %s" % (activate, shlex.quote(_wsl_path(workdir)), cmd)
             if activate else "cd %s && %s" % (shlex.quote(_wsl_path(workdir)), cmd))
    full = ["wsl.exe", "-d", distro, "--", "bash", "-lc", inner]
    return subprocess.run(full, capture_output=True, text=True)


def run(cmd, backend=None, workdir="."):
    """在指定后端跑一条 gapseq 命令。返回 subprocess.CompletedProcess。"""
    backend = backend or os.environ.get("GEMFLOW_GAPSEQ_BACKEND", "auto")
    if backend == "auto":
        backend = detect_backend()
    if backend == "docker":
        return _run_docker(cmd, workdir)
    if backend == "local":
        return _run_local(cmd, workdir)
    if backend == "wsl":
        return _run_wsl(cmd, workdir)
    raise ValueError("未知后端 %r（可用：docker / local / wsl）" % backend)


def run_steps(steps, backend=None, workdir=".", on_output=None):
    """顺序跑一串 gapseq 命令，返回 [(cmd, returncode)]；某步失败即停。

    on_output(cmd, returncode, output) 可选回调，用于打印/记日志。
    """
    results = []
    for cmd in steps:
        p = run(cmd, backend=backend, workdir=workdir)
        out = (p.stdout or "") + (p.stderr or "")
        if on_output:
            on_output(cmd, p.returncode, out)
        results.append((cmd, p.returncode))
        if p.returncode != 0:
            break
    return results
