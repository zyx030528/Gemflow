#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow dedupe — 重复反应/代谢物检测与移除（refineGEMs 薄包装）。

调 refineGEMs 的 resolve_duplicates（Bäuerle et al. 2023），
--apply 1 时写 model_deduped.xml（不覆盖 model.xml）。
"""
from __future__ import annotations

from gemflow.core.tools import _log, _run_dir, run_bridge


def dedupe(run_id: str, model: str = "", apply: bool = False) -> dict:
    d = _run_dir(run_id)
    mp = model or str(d / "model.xml")
    ev = d / "evidence"
    ev.mkdir(exist_ok=True)

    res = run_bridge("dedupe", mp, str(ev))
    if "removed_reactions" not in res:
        return {"run_id": run_id, "error": res}

    _log(run_id, "R13_duplicate_removal", "dedupe", "model.xml",
         "refineGEMs resolve_duplicates (Bäuerle 2023)")
    return {"run_id": run_id,
            "removed_reactions": res["removed_reactions"],
            "removed_metabolites": res["removed_metabolites"],
            "model_deduped": res.get("model_deduped"),
            "next_step": ("无重复反应/代谢物" if res["removed_reactions"] == 0
                          else "model_deduped.xml 已生成")}
