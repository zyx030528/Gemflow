#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow 调用已发表工具的统一入口（subprocess 调度，不污染主环境）。

每个外部工具跑在独立 conda 环境，gemflow 用 conda run -n <env> 调一个桥接脚本，
桥接脚本（scripts/refinegems_bridge.py）在对方环境里 import 已发表工具干活，
把结果写成 evidence TSV + stdout JSON。gemflow 侧只做：传参 → 存证据 → 写 curation log。
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

REFINEGEMS_ENV = "refinegems"
BRIDGE_NAME = "scripts/refinegems_bridge.py"


def _repo() -> Path:
    return Path(os.environ.get("GEMFLOW_HOME")
                or os.path.dirname(os.path.abspath(__file__)))


def run_bridge(cmd: str, model_path: str, outdir: str,
               timeout: int = 3600) -> dict:
    """Run scripts/refinegems_bridge.py in the refinegems env, return JSON."""
    bridge = _repo() / BRIDGE_NAME
    r = subprocess.run(
        ["conda", "run", "-n", REFINEGEMS_ENV, "python",
         str(bridge), cmd, str(model_path), str(outdir)],
        capture_output=True, text=True, timeout=timeout)
    # stdout 可能夹杂 "Scaling..." 日志，取首个 '{' 到末个 '}'
    out = r.stdout or ""
    i, j = out.find("{"), out.rfind("}")
    if i >= 0 and j > i:
        try:
            return json.loads(out[i:j + 1])
        except Exception:
            pass
    return {"returncode": r.returncode,
            "stdout_tail": out[-2000:],
            "stderr_tail": (r.stderr or "")[-2000:]}


def _run_dir(run_id: str) -> Path:
    from gemflow.core import workflow as w
    return w._run_dir(run_id)


def _log(run_id: str, rule: str, action: str, target: str, evidence: str):
    import time
    p = _run_dir(run_id) / "curation_log.md"
    with p.open("a", encoding="utf-8") as f:
        f.write(f"\n## {time.strftime('%Y-%m-%d %H:%M:%S')} — {rule}\n"
                f"- action: `{action}`\n- target: `{target}`\n- evidence: {evidence}\n")
    return p
