#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow egc — energy-generating cycle detection (R12, Phase 0).

Method (Fritzemeier et al. 2017 / loopless FBA):
  close every exchange (zero net flux with the environment), add an
  ATP-synthesis probe (ADP + Pi -> ATP + H2O) and an NADH probe
  (NAD+ + H+ -> NADH), maximise each.  A positive probe flux while all
  exchanges are closed means the model can manufacture energy from
  nothing — i.e. an energy-generating cycle.  loopless_solution is used
  to confirm: if the loopless probe flux collapses to ~0 while the plain
  FBA stays positive, the production is a thermodynamic cycle.

Writes runs/<id>/evidence/egc_report.tsv and appends to curation_log.md.
"""
from __future__ import annotations

import csv
import time
from pathlib import Path

import cobra


def _run_dir(run_id: str) -> Path:
    from gemflow.core import workflow as w
    return w._run_dir(run_id)


def _model_path(run_id: str, model: str) -> Path:
    if model:
        return Path(model).expanduser()
    return _run_dir(run_id) / "model.xml"


def _find(m, cpd):
    return next((x for x in m.metabolites if x.id.split("_")[0] == cpd), None)


def detect(model: "cobra.Model") -> list[dict]:
    m = model.copy()
    # 关闭全部交换 → 与环境零净通量
    for r in m.reactions:
        if r.id.startswith("EX_"):
            r.bounds = (0.0, 0.0)

    probes = []
    adp, pi, atp, h2o = (_find(m, c) for c in
                         ("cpd00008", "cpd00009", "cpd00002", "cpd00001"))
    if all((adp, pi, atp, h2o)):
        r = cobra.Reaction("EGC_PROBE_ATP")
        r.bounds = (0.0, 1000.0)
        m.add_reactions([r])
        r.add_metabolites({adp: -1, pi: -1, atp: 1, h2o: 1})
        probes.append(("ATP", r))

    nad, nadh, h = (_find(m, c) for c in
                    ("cpd00003", "cpd00004", "cpd00067"))
    if all((nad, nadh, h)):
        r = cobra.Reaction("EGC_PROBE_NADH")
        r.bounds = (0.0, 1000.0)
        m.add_reactions([r])
        r.add_metabolites({nad: -1, h: -1, nadh: 1})
        probes.append(("NADH", r))

    from cobra.flux_analysis import loopless_solution

    results = []
    for name, probe in probes:
        m.objective = probe
        sol = m.optimize()
        normal = float(sol.objective_value) if sol.status == "optimal" else 0.0
        loopless = normal
        carriers = []
        if normal > 1e-6:
            carriers = [rid for rid, v in sol.fluxes.items()
                        if abs(v) > 1e-6 and not rid.startswith("EX_")][:20]
            try:
                ll = loopless_solution(m)
                loopless = float(ll.fluxes.get(probe.id, 0.0))
            except Exception:
                loopless = normal
        verdict = ("cycle" if normal > 1e-6 and loopless < 1e-6
                   else "net_production" if normal > 1e-6 else "none")
        results.append({
            "probe": name,
            "flux_closed": round(normal, 4),
            "flux_loopless": round(loopless, 4),
            "verdict": verdict,
            "carrier_reactions": ";".join(carriers),
        })
    return results


def egc(run_id: str, model: str = "", apply: bool = False) -> dict:
    mp = _model_path(run_id, model)
    if not mp.exists():
        raise FileNotFoundError(f"model not found: {mp}")
    m = cobra.io.read_sbml_model(str(mp))
    results = detect(m)

    d = _run_dir(run_id)
    ev = d / "evidence"
    ev.mkdir(exist_ok=True)
    out = ev / "egc_report.tsv"
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["probe", "flux_closed",
                                          "flux_loopless", "verdict",
                                          "carrier_reactions"],
                           delimiter="\t")
        w.writeheader()
        w.writerows(results)

    n_cycles = sum(1 for r in results if r["verdict"] == "cycle")
    (d / "curation_log.md").open("a", encoding="utf-8").write(
        f"\n## {time.strftime('%Y-%m-%d %H:%M:%S')} — R12_energy_generating_cycle\n"
        f"- action: `detect_egc`\n- target: `{mp.name}`\n"
        f"- evidence: loopless FBA (Fritzemeier 2017)\n"
        f"- result: {n_cycles} energy-generating cycle(s) found\n")
    return {"run_id": run_id, "n_cycles": n_cycles, "results": results,
            "report": str(out),
            "next_step": ("gemflow curate 手工 seal 环成员" if n_cycles
                          else "无能量环，进入下一步")}
