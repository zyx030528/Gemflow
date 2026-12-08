#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow orphan — 孤儿/死端/断连代谢物检测（refineGEMs 薄包装）。

调 refineGEMs 的 get_orphans_deadends_disconnected（Bäuerle et al. 2023），
输出 runs/<id>/evidence/orphan_report.tsv + 写 curation_log。
"""
from __future__ import annotations

from gemflow.core.tools import _log, _run_dir, run_bridge


def orphan(run_id: str, model: str = "") -> dict:
    d = _run_dir(run_id)
    mp = model or str(d / "model.xml")
    ev = d / "evidence"
    ev.mkdir(exist_ok=True)

    res = run_bridge("orphan", mp, str(ev))
    if "orphans" not in res:
        res.setdefault("next_step",
                       "检查 refinegems 环境或模型路径")
        return {"run_id": run_id, "error": res}

    _log(run_id, "R14_orphan_metabolite", "detect_orphans", "model.xml",
         "refineGEMs get_orphans_deadends_disconnected (Bäuerle 2023)")
    return {"run_id": run_id,
            "orphans": res["orphans"], "deadends": res["deadends"],
            "disconnected": res["disconnected"], "report": res["report"],
            "next_step": ("gemflow curate 手动清理孤儿/死端" if res["orphans"]
                          else "无孤儿/死端")}
