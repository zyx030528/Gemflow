#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow prepare-chem — 质量/电荷配平（MCC 薄包装，R9）。

调 MassChargeCuration（Mostolizadeh et al. 2026, Microbiol Spectr），
输出 runs/<id>/evidence/chem_evidence.tsv + 写 curation_log。
"""
from __future__ import annotations

from gemflow.core.tools import _log, _run_dir, run_bridge


def prepare_chem(run_id: str, model: str = "") -> dict:
    d = _run_dir(run_id)
    mp = model or str(d / "model.xml")
    ev = d / "evidence"
    ev.mkdir(exist_ok=True)

    res = run_bridge("chem", mp, str(ev))
    if res.get("error"):
        return {"run_id": run_id, "error": res["error"],
                "next_step": "检查 MCC 的 ModelSEED 数据源"}

    _log(run_id, "R9_mass_charge_balance", "prepare_chem", "model.xml",
         "MassChargeCuration / MCC (Mostolizadeh 2026)")
    return {"run_id": run_id, **res,
            "next_step": "配平结果见 evidence/chem_evidence.tsv"}
