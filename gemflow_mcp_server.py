#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow MCP server.

Exposes the deterministic gemflow CLI/API as MCP tools and resources so a local
LLM host (Cline / Claude Desktop / Continue / mcp-client / mcpo) can drive it.

The server is deliberately thin:
  - long stages are started detached and polled with status;
  - analysis/community/compare are explicit tool calls;
  - no arbitrary shell is exposed;
  - run IDs are validated by the underlying gemflow_workflow helpers.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# Make the checkout importable when run directly from the repo.
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from mcp.server.mcpserver import MCPServer
    _MCP_V2 = True
except Exception:  # pragma: no cover - MCP 1.x fallback
    from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore
    _MCP_V2 = False

import gemflow_community as community
import gemflow_compare as compare
import gemflow_validate as validate
import gemflow_workflow as w

INSTRUCTIONS = """gemflow: genome -> gapseq GEM -> evidence curation -> analysis -> community.

Use gemflow_run/init/configure/start to build, status/next to poll, continue to
answer a pending question, analyze/report for results, validate/review for
accuracy, and community/compare for multi-species work.

Never claim a model is validated without a dataset. Every model edit must carry
evidence; prefer curate/review over ad-hoc edits.
"""

mcp = MCPServer(
    "gemflow",
    instructions=INSTRUCTIONS,
    description="Deterministic genome-scale metabolic model workflow (gapseq + evidence + validation).",
)


def _jsonable(value):
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


@mcp.tool(description="Show the gemflow command map and the recommended workflow.")
def gemflow_guide() -> dict:
    return {
        "workflow": [
            "gemflow_init(genome, domain_hint, run_id)",
            "gemflow_configure(run_id, domain, profile, medium, threads)",
            "gemflow_start(run_id)",
            "gemflow_status(run_id) / gemflow_next(run_id)",
            "gemflow_continue(run_id, answers)",
            "gemflow_analyze(run_id)",
            "gemflow_validate(run_id, kind, dataset)",
            "gemflow_community(config)",
        ],
        "rules": [
            "no evidence -> no model edit",
            "never tune expected values to fit the model",
            "validation needs the same medium/O2/conditions",
        ],
        "docs": str(ROOT / "SKILL.md"),
    }


@mcp.tool(description="List local gemflow runs and whether eggNOG output exists.")
def gemflow_list_runs() -> list[dict]:
    runs = w.RUNS
    out = []
    for d in sorted(p for p in runs.glob("*") if p.is_dir()):
        cfg = {}
        cfg_path = d / "gapseq_config.yaml"
        if cfg_path.exists():
            try:
                import yaml
                cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
            except Exception:
                cfg = {}
        faa = next((d / n for n in ("genome.faa", "annotation_input.faa")
                    if (d / n).exists()), None)
        fna = d / "genome.fna"
        src = faa or (fna if fna.exists() else None)
        out.append({
            "run_id": d.name,
            "domain": cfg.get("domain"),
            "profile": cfg.get("profile"),
            "input": str(src) if src else None,
            "eggnog": (d / "eggnog" / "annotation.emapper.annotations").exists(),
            "model": str(d / "model.xml") if (d / "model.xml").exists() else None,
        })
    return out


@mcp.tool(description="Create a new gemflow run from a genome path.")
def gemflow_init(genome: str, domain_hint: str = "", run_id: str = "") -> dict:
    return _jsonable(w.init_run(genome, domain_hint, run_id))


@mcp.tool(description="Write gapseq_config.yaml for an existing run.")
def gemflow_configure(run_id: str, domain: str = "auto", profile: str = "heterotroph_glucose",
                      bitscore: int = 200, pathways: str = "all",
                      medium: str = "auto", threads: int = 0,
                      interactive: bool = True) -> dict:
    return _jsonable(w.configure_run(
        run_id, domain=domain, bitscore=bitscore, pathways=pathways,
        medium=medium, threads=threads, profile=profile, interactive=interactive))


@mcp.tool(description="Start the detached gapseq job for a configured run.")
def gemflow_start(run_id: str) -> dict:
    return _jsonable(w.start_run(run_id))


@mcp.tool(description="Compact status: stages, running, model, next question.")
def gemflow_status(run_id: str) -> dict:
    s = w.status_run(run_id)
    q = s.get("question") or {}
    return {
        "run_id": run_id,
        "step": s.get("step"),
        "running": s.get("running"),
        "stages": s.get("stages"),
        "model": s.get("model"),
        "failed_stages": s.get("failed_stages"),
        "question": {"stage": q.get("stage"), "title": q.get("title"),
                     "fields": q.get("fields")} if q else None,
        "next_step": s.get("next_step"),
    }


@mcp.tool(description="Return the next pending question, or null.")
def gemflow_next(run_id: str) -> dict | None:
    s = w.status_run(run_id)
    return s.get("question") if s.get("step") == "awaiting_input" else None


@mcp.tool(description="Answer the pending question and run the next stage.")
def gemflow_continue(run_id: str, answers: dict | None = None) -> dict:
    return _jsonable(w.continue_run(run_id, answers or {}))


@mcp.tool(description="Run downstream probes on the current model (can take minutes).")
def gemflow_analyze(run_id: str, analyses: str = "substrate_screen,auxotrophy_dropone,fva,knockout_essential,thermo") -> dict:
    wanted = [x.strip() for x in analyses.split(",") if x.strip()]
    return _jsonable(w.analyze_run(run_id, wanted))


@mcp.tool(description="Write report.md and return model/analysis paths.")
def gemflow_report(run_id: str) -> dict:
    return _jsonable(w.report_run(run_id))


@mcp.tool(description="Import an eggNOG-mapper annotations TSV (+ optional .hits).")
def gemflow_import_eggnog(run_id: str, annotations: str, hits: str = "") -> dict:
    import gemflow_correct as gc
    return _jsonable(gc.import_eggnog_tsv(run_id, annotations, hits_path=hits))


@mcp.tool(description="One-line run: find (+optional official eggNOG/InterPro annotation), stop at --stop (default find). wait=false starts detached.")
def gemflow_run(genome: str, domain_hint: str = "", profile: str = "",
                threads: int = 0, bitscore: int = 200,
                medium: str = "auto", run_id: str = "",
                eggnog: bool = False, interpro: bool = False,
                stop: str = "find", poll: float = 10.0,
                wait: bool = True) -> dict:
    if wait:
        return _jsonable(w.run_one_line(
            genome, domain_hint=domain_hint, profile=profile, threads=threads,
            bitscore=bitscore, medium=medium, run_id=run_id, eggnog=eggnog,
            interpro=interpro, stop=stop, poll=poll))
    init = w.init_run(genome, domain_hint, run_id)
    rid = init["run_id"]
    domain = domain_hint or init.get("domain") or "auto"
    if str(domain).lower() not in ("bacteria", "archaea"):
        raise ValueError("domain is required: Bacteria or Archaea")
    w.configure_run(
        rid, domain=str(domain).capitalize(),
        bitscore=bitscore, pathways="all", medium=medium, threads=threads,
        profile=profile or init.get("suggested_profile") or "",
        interactive=True)
    started = w.start_run(rid, skip_question=True)
    return {"run_id": rid, "status": "started", "start": started,
            "next_step": "gemflow_status; then gemflow_run is not needed again"}


@mcp.tool(description="Annotation-driven pre-draft correction. apply 0=report, 1=apply+redraft. Scope: --rxns/--rxn-file or all.")
def gemflow_revise(run_id: str, rxns: str = "", rxn_file: str = "",
                   apply: int = 0, evalue: float = 1e-10,
                   pident: float = 30.0, qcov: float = 75.0,
                   scov: float = 70.0, threshold: float = 200.0) -> dict:
    import gemflow_revise
    return _jsonable(gemflow_revise.revise(
        run_id,
        rxns=[x.strip() for x in rxns.split(",") if x.strip()] or None,
        rxn_file=rxn_file, apply_level=apply, evalue=evalue, pident=pident,
        qcov=qcov, scov=scov, threshold=threshold))


@mcp.tool(description="Continue a run: draft -> medium -> fill -> analyze (optional memote).")
def gemflow_build(run_id: str, medium: str = "", memote: bool = False,
                  analyze: bool = True, poll: float = 10.0) -> dict:
    return _jsonable(w.build_run(run_id, medium=medium, memote=memote,
                                 analyze=analyze, poll=poll))


@mcp.tool(description="Full-auto chain: find -> annotate -> revise(auto) -> build -> analyze (+community).")
def gemflow_all(genome: str, domain_hint: str = "", profile: str = "",
                threads: int = 0, bitscore: int = 200,
                medium: str = "auto", run_id: str = "",
                eggnog: bool = False, interpro: bool = False,
                revise: bool = False, memote: bool = False,
                community: str = "", poll: float = 10.0) -> dict:
    return _jsonable(w.all_run(
        genome, domain_hint=domain_hint, profile=profile, threads=threads,
        bitscore=bitscore, medium=medium, run_id=run_id, eggnog=eggnog,
        interpro=interpro, revise=revise, memote=memote,
        community_config=community, poll=poll))


@mcp.tool(description="Score a model against a validation TSV (auxotrophy/substrate/essential/growth).")
def gemflow_validate(run_id: str, kind: str, dataset: str) -> dict:
    return _jsonable(validate.validate(run_id, dataset, kind))


@mcp.tool(description="List validation mismatches and suggested rules without applying.")
def gemflow_review(run_id: str, kind: str, dataset: str) -> dict:
    return _jsonable(validate.review(run_id, dataset, kind))


@mcp.tool(description="Build and simulate a 2+ member community from a YAML config.")
def gemflow_community(config: str, fixed_value: float = 0.05) -> dict:
    return _jsonable(community.simulate_config(config, fixed_value=fixed_value))


@mcp.tool(description="Compare a gemflow model with a manual model under one medium.")
def gemflow_compare(run_id: str, manual: str, medium: str = "") -> dict:
    return _jsonable(compare.compare_models(run_id, manual, medium))


@mcp.resource("gemflow://guide")
def guide_resource() -> str:
    return (ROOT / "docs" / "user_guide_zh.md").read_text(encoding="utf-8")


@mcp.resource("gemflow://runs")
def runs_resource() -> str:
    return json.dumps(gemflow_list_runs(), ensure_ascii=False, indent=2)


@mcp.prompt(description="Short workflow prompt for a local LLM.")
def gemflow_workflow(goal: str = "build and validate a GEM") -> str:
    return (
        "You are operating gemflow through MCP. "
        f"Goal: {goal}. "
        "First call gemflow_list_runs; never invent a run_id. "
        "Preferred one-line flow: gemflow_run (optionally eggnog/interpro) "
        "-> gemflow_revise -> gemflow_build; or gemflow_all for the full "
        "chain. Poll gemflow_status between long stages. "
        "After analyze, use gemflow_validate with an experimental TSV; "
        "never change expected values to improve accuracy. "
        "For edits, call review/curate with rationale and evidence."
    )


def main() -> None:
    transport = os.environ.get("GEMFLOW_MCP_TRANSPORT", "stdio")
    if transport == "streamable-http":
        mcp.run(transport="streamable-http",
                host=os.environ.get("GEMFLOW_MCP_HOST", "127.0.0.1"),
                port=int(os.environ.get("GEMFLOW_MCP_PORT", "8766")))
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
