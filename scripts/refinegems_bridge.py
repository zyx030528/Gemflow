#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""refineGEMs 桥接脚本 —— 跑在 refinegems 环境里，gemflow 用 subprocess 调它。

用法：
  conda run -n refinegems python scripts/refinegems_bridge.py orphan <model> <outdir>
  conda run -n refinegems python scripts/refinegems_bridge.py dedupe <model> <outdir>
  conda run -n refinegems python scripts/refinegems_bridge.py egc    <model> <outdir>
  conda run -n refinegems python scripts/refinegems_bridge.py chem   <model> <outdir>

输出：stdout 一段 JSON 摘要；证据文件写到 <outdir>。
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import cobra


def _write_tsv(path, rows, header):
    with open(path, "w", newline="", encoding="utf-8") as f:
        f.write("\t".join(header) + "\n")
        for r in rows:
            f.write("\t".join(str(x) for x in r) + "\n")


def cmd_orphan(model, outdir):
    from refinegems.analysis.investigate import get_orphans_deadends_disconnected
    orphans, deadends, disconnected = get_orphans_deadends_disconnected(model)
    rows = []
    for cat, lst in (("orphan", orphans), ("deadend", deadends),
                     ("disconnected", disconnected)):
        rows += [(m, cat) for m in lst]
    _write_tsv(os.path.join(outdir, "orphan_report.tsv"),
               rows, ["metabolite", "category"])
    return {"orphans": len(orphans), "deadends": len(deadends),
            "disconnected": len(disconnected),
            "report": os.path.join(outdir, "orphan_report.tsv")}


def cmd_dedupe(model, outdir):
    from refinegems.curation.curate import resolve_duplicates
    n_rx_before = len(model.reactions)
    n_met_before = len(model.metabolites)
    m2 = resolve_duplicates(model, check_reac=True, remove_dupl_reac=True)
    out_model = os.path.join(outdir, "model_deduped.xml")
    cobra.io.write_sbml_model(m2, out_model)
    return {"removed_reactions": n_rx_before - len(m2.reactions),
            "removed_metabolites": n_met_before - len(m2.metabolites),
            "model_deduped": out_model}


def cmd_egc(model_path, outdir):
    # 走已证明能跑的 CLI，但指定我们模型的区室 c0,e0
    r = subprocess.run(
        ["refinegems", "refine", "egcs", model_path,
         "--compartment", "c0,e0"],
        capture_output=True, text=True)
    return {"returncode": r.returncode,
            "stdout_tail": (r.stdout or "")[-1500:],
            "stderr_tail": (r.stderr or "")[-800:]}


def cmd_chem(model, outdir):
    # R9 默认只"检测 + 标记"（秒级），不做 SMT 求解。
    # 用 refineGEMs 的化学计量检查 get_mass_charge_unbalanced。
    from refinegems.analysis.investigate import get_mass_charge_unbalanced
    a, b = get_mass_charge_unbalanced(model)
    rows = [("reaction", x) for x in a] + [("metabolite", x) for x in b]
    _write_tsv(os.path.join(outdir, "chem_evidence.tsv"),
               rows, ["entity_type", "id"])
    return {"unbalanced_reactions": len(a),
            "unbalanced_metabolites": len(b),
            "report": os.path.join(outdir, "chem_evidence.tsv")}


def main():
    cmd, model_path, outdir = sys.argv[1], sys.argv[2], sys.argv[3]
    Path(outdir).mkdir(parents=True, exist_ok=True)
    model = cobra.io.read_sbml_model(model_path)
    fns = {"orphan": cmd_orphan, "dedupe": cmd_dedupe,
           "egc": lambda m, o: cmd_egc(model_path, o), "chem": cmd_chem}
    res = fns[cmd](model, outdir)
    print(json.dumps(res, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
