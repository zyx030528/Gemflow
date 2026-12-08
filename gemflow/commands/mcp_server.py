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
import re
import shlex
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

from gemflow.commands import community as community
from gemflow.commands import compare as compare
from gemflow.commands import validate as validate
from gemflow.core import workflow as w

from gemflow.commands.mcp_envelope import (
    GFlowError, Roots, cli_all, cli_build, cli_revise, cli_run, echo, envelope,
)

__version__ = "0.2.0"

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


_ACCESSION = re.compile(r"^GC[AF]_\d+\.\d+$")


def _chk_input(path, what: str = "path"):
    """Enforce the roots whitelist for a filesystem path argument.

    NCBI accessions and non-path tokens (auto/empty) pass through untouched.
    """
    if not path:
        return path
    s = str(path)
    if _ACCESSION.match(s) or s in ("auto", "none"):
        return s
    roots = Roots.from_env()
    return str(roots.check_input(s, what))


@mcp.tool(description="Create a new gemflow run from a genome path.")
@envelope
def gemflow_init(genome: str, domain_hint: str = "", run_id: str = "") -> dict:
    return _jsonable(w.init_run(_chk_input(genome, "genome"), domain_hint, run_id))


@mcp.tool(description="Write gapseq_config.yaml for an existing run.")
@envelope
def gemflow_configure(run_id: str, domain: str = "auto", profile: str = "heterotroph_glucose",
                      bitscore: int = 200, pathways: str = "all",
                      medium: str = "auto", threads: int = 0,
                      interactive: bool = True) -> dict:
    return _jsonable(w.configure_run(
        run_id, domain=domain, bitscore=bitscore, pathways=pathways,
        medium=medium, threads=threads, profile=profile, interactive=interactive))


@mcp.tool(description="Start the detached gapseq job for a configured run.")
@envelope
def gemflow_start(run_id: str) -> dict:
    return _jsonable(w.start_run(run_id))


@mcp.tool(description="List existing run ids under the runs root.")
@envelope
def gemflow_list_runs() -> dict:
    ids = sorted(d.name for d in w.RUNS.glob("*")
                 if d.is_dir() and (d / "gemflow_state.json").exists())
    return _jsonable({"n": len(ids), "runs": ids})


@mcp.tool(description="Live N ticks: status + newest stage log growth (demo/GIF friendly).")
@envelope
def gemflow_watch(run_id: str, interval: float = 5.0, iterations: int = 6) -> dict:
    return _jsonable(w.watch_run(run_id, interval=interval,
                                 iterations=iterations))


@mcp.tool(description="Compact status: stages, running, model, next question.")
@envelope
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
@envelope
def gemflow_next(run_id: str) -> dict | None:
    s = w.status_run(run_id)
    return s.get("question") if s.get("step") == "awaiting_input" else None


@mcp.tool(description="Answer the pending question and run the next stage.")
@envelope
def gemflow_continue(run_id: str, answers: dict | None = None) -> dict:
    return _jsonable(w.continue_run(run_id, answers or {}))


@mcp.tool(description="Run downstream probes on the current model (can take minutes).")
@envelope
def gemflow_analyze(run_id: str, analyses: str = "substrate_screen,auxotrophy_dropone,fva,knockout_essential,thermo") -> dict:
    wanted = [x.strip() for x in analyses.split(",") if x.strip()]
    return _jsonable(w.analyze_run(run_id, wanted))


@mcp.tool(description="LLM literature facts via Europe PMC + LLM extraction (no model edits).")
@envelope
def gemflow_research(run_id: str, species: str = "",
                     phenotypes: str = "auxotrophy,substrate,essential",
                     max_papers: int = 15, max_per_query: int = 10,
                     temperature: float = 0.0, repeats: int = 1,
                     replace: bool = False, substrates: str = "") -> dict:
    from gemflow.commands import research as gr
    return _jsonable(gr.research(run_id, species, phenotypes, max_per_query,
                                 max_papers, temperature=temperature,
                                 repeats=repeats, replace=replace,
                                 substrates=substrates))


@mcp.tool(description="Verify fact PMIDs against Europe PMC (existence + quote consistency).")
@envelope
def gemflow_verify_citations(run_id: str) -> dict:
    from gemflow.commands import research as gr
    return _jsonable(gr.verify_citations(run_id))


@mcp.tool(description="Import verified facts into expected_*.tsv (auxotrophy/substrate/essential; strict excludes hypotheses).")
@envelope
def gemflow_apply_facts(run_id: str, kinds: str = "auxotrophy,substrate,essential",
                        gene_map: str = "", strict: bool = True) -> dict:
    from gemflow.commands import research as gr
    return _jsonable(gr.apply_facts(run_id, kinds=kinds, gene_map=gene_map,
                                    strict=strict))


@mcp.tool(description="A/B/C three-layer ablation vs a gold TSV (gapseq -> curated -> LLM facts coverage; --curated-c gives C').")
@envelope
def gemflow_ablation(run_id: str, kind: str, dataset: str,
                     baseline: str = "", curated: str = "",
                     curated_c: str = "") -> dict:
    from gemflow.commands import ablation as gemflow_ablation
    return _jsonable(gemflow_ablation.ablation(
        run_id, kind, _chk_input(dataset, "gold dataset"), baseline, curated,
        curated_c))


@mcp.tool(description="Write report.md and return model/analysis paths.")
@envelope
def gemflow_report(run_id: str) -> dict:
    return _jsonable(w.report_run(run_id))


@mcp.tool(description="Run official MEMOTE after fill; returns score and failed-test summary.")
@envelope
def gemflow_memote(run_id: str, model: str = "", timeout: int = 900) -> dict:
    from gemflow.commands import memote as gemflow_memote
    return _jsonable(gemflow_memote.run_memote(run_id, model, timeout))


@mcp.tool(description="Apply model-level curation ops (seal_exchange/set_medium) with rationale + evidence.")
@envelope
def gemflow_curate(run_id: str, operations: list, rationale: str = "",
                   evidence: str = "") -> dict:
    return _jsonable(w.curate_run(run_id, operations, rationale, evidence))


@mcp.tool(description="Import an eggNOG-mapper annotations TSV (+ optional .hits).")
@envelope
def gemflow_import_eggnog(run_id: str, annotations: str, hits: str = "") -> dict:
    from gemflow.commands import correct as gc
    return _jsonable(gc.import_eggnog_tsv(
        run_id, _chk_input(annotations, "annotations"),
        hits_path=_chk_input(hits, "hits") if hits else ""))


@mcp.tool(description="One-line run: find (+optional official eggNOG/InterPro annotation), stop at --stop (default find). wait=false starts detached.")
@envelope
def gemflow_run(genome: str, domain_hint: str = "", profile: str = "",
                threads: int = 0, bitscore: int = 200,
                medium: str = "auto", run_id: str = "",
                eggnog: bool = False, interpro: bool = False,
                stop: str = "find", poll: float = 10.0,
                wait: bool = True) -> dict:
    genome_ok = _chk_input(genome, "genome")
    if wait:
        res = _jsonable(w.run_one_line(
            genome_ok, domain_hint=domain_hint,
            profile=profile, threads=threads,
            bitscore=bitscore, medium=medium, run_id=run_id, eggnog=eggnog,
            interpro=interpro, stop=stop, poll=poll))
        cfg = {}
        try:
            cfg = w._load_state(res["run_id"]).get("config") or {}
        except Exception:
            cfg = {}
        return echo(res, cli_run(genome, domain_hint, profile, threads,
                                   bitscore, medium, run_id, eggnog, interpro,
                                   stop), cfg)
    init = w.init_run(genome_ok, domain_hint, run_id)
    rid = init["run_id"]
    domain = domain_hint or init.get("domain") or "auto"
    if str(domain).lower() not in ("bacteria", "archaea"):
        raise GFlowError("BAD_ARGS", "domain is required: Bacteria or Archaea",
                         "args.domain")
    w.configure_run(
        rid, domain=str(domain).capitalize(),
        bitscore=bitscore, pathways="all", medium=medium, threads=threads,
        profile=profile or init.get("suggested_profile") or "",
        interactive=True)
    started = w.start_run(rid, skip_question=True)
    data = {"run_id": rid, "status": "started", "start": started,
            "next_step": "poll gemflow_status"}
    return echo(data, cli_run(genome, domain_hint, profile, threads,
                                bitscore, medium, run_id, eggnog, interpro,
                                stop),
                 w._load_state(rid).get("config") or {})


@mcp.tool(description="Annotation-driven pre-draft correction. apply 0=report, 1=apply+redraft. Scope: --rxns/--rxn-file or all.")
@envelope
def gemflow_revise(run_id: str, rxns: str = "", rxn_file: str = "",
                   apply: int = 0, evalue: float = 1e-10,
                   pident: float = 30.0, qcov: float = 75.0,
                   scov: float = 70.0, threshold: float = 200.0) -> dict:
    from gemflow.commands import revise as gemflow_revise
    rxns_list = [x.strip() for x in rxns.split(",") if x.strip()] or []
    rxn_file_ok = _chk_input(rxn_file, "rxn_file") if rxn_file else ""
    res = _jsonable(gemflow_revise.revise(
        run_id, rxns=rxns_list or None, rxn_file=rxn_file_ok,
        apply_level=apply, evalue=evalue, pident=pident,
        qcov=qcov, scov=scov, threshold=threshold))
    cfg_json = {
        "apply": apply, "evalue": evalue, "pident": pident,
        "qcov": qcov, "scov": scov, "threshold": threshold,
        "scope": rxns_list or (rxn_file_ok or "all"),
    }
    return echo(res, cli_revise(run_id, rxns_list, rxn_file_ok, apply,
                                  evalue, pident, qcov, scov, threshold),
                 cfg_json)


@mcp.tool(description="Continue a run: draft -> medium -> fill -> analyze (optional memote).")
@envelope
def gemflow_build(run_id: str, medium: str = "", memote: bool = False,
                  analyze: bool = True, poll: float = 10.0) -> dict:
    medium_ok = _chk_input(medium, "medium") if medium else ""
    res = _jsonable(w.build_run(
        run_id, medium=medium_ok, memote=memote, analyze=analyze, poll=poll))
    return echo(res, cli_build(run_id, medium_ok, memote, analyze),
                 {"medium": medium_ok, "memote": memote, "analyze": analyze})


@mcp.tool(description="Full-auto chain: find -> annotate -> revise(auto) -> build -> analyze (+community).")
@envelope
def gemflow_all(genome: str, domain_hint: str = "", profile: str = "",
                threads: int = 0, bitscore: int = 200,
                medium: str = "auto", run_id: str = "",
                eggnog: bool = False, interpro: bool = False,
                revise: bool = False, memote: bool = False,
                community: str = "", poll: float = 10.0) -> dict:
    res = _jsonable(w.all_run(
        _chk_input(genome, "genome"), domain_hint=domain_hint, profile=profile,
        threads=threads, bitscore=bitscore, medium=medium, run_id=run_id,
        eggnog=eggnog, interpro=interpro, revise=revise, memote=memote,
        community_config=_chk_input(community, "community config")
        if community else "", poll=poll))
    cfg_json = {
        "eggnog": eggnog, "interpro": interpro, "revise": revise,
        "memote": memote, "community": community,
        "medium": medium, "bitscore": bitscore, "threads": threads,
    }
    return echo(res, cli_all(genome, domain_hint, profile, threads,
                               bitscore, medium, run_id, eggnog, interpro,
                               revise, memote, community), cfg_json)


@mcp.tool(description="Score a model against a validation TSV (auxotrophy/substrate/essential/growth).")
@envelope
def gemflow_validate(run_id: str, kind: str, dataset: str) -> dict:
    return _jsonable(validate.validate(
        run_id, _chk_input(dataset, "dataset"), kind))


@mcp.tool(description="List validation mismatches and suggested rules without applying.")
@envelope
def gemflow_review(run_id: str, kind: str, dataset: str) -> dict:
    return _jsonable(validate.review(
        run_id, _chk_input(dataset, "dataset"), kind))


@mcp.tool(description="Build and simulate a 2+ member community from a YAML config.")
@envelope
def gemflow_community(config: str, fixed_value: float = 0.05) -> dict:
    return _jsonable(community.simulate_config(
        _chk_input(config, "community config"), fixed_value=fixed_value))


@mcp.tool(description="Compare a gemflow model with a manual model under one medium.")
@envelope
def gemflow_compare(run_id: str, manual: str, medium: str = "") -> dict:
    return _jsonable(compare.compare_models(
        run_id, _chk_input(manual, "manual model"),
        medium_csv=_chk_input(medium, "medium") if medium else ""))


@mcp.tool(description="Runtime environment snapshot: versions, roots, tool availability.")
@envelope
def gemflow_get_environment() -> dict:
    import platform
    import shutil

    def _importable(mod: str) -> bool:
        try:
            __import__(mod)
            return True
        except Exception:
            return False

    roots = Roots.from_env()
    return {
        "version": __version__,
        "python": platform.python_version(),
        "platform": platform.system(),
        "roots": {
            "runs": str(roots.runs),
            "data": str(roots.data),
            "read": [str(p) for p in roots.read],
        },
        "data_dir_exists": roots.data.exists(),
        "content_max_bytes": roots.content_max_bytes,
        "tools": {
            "gapseq": bool(shutil.which("gapseq")),
            "emapper": bool(shutil.which("emapper.py")),
            "interproscan": bool(shutil.which("interproscan.sh")
                                 or shutil.which("interproscan")),
            "cobra": _importable("cobra"),
            "memote": _importable("memote"),
            "micom": _importable("micom"),
        },
    }


@mcp.resource("gemflow://guide")
def guide_resource() -> str:
    return (ROOT / "docs" / "user_guide_zh.md").read_text(encoding="utf-8")


@mcp.resource("gemflow://runs")
def runs_resource() -> str:
    data = gemflow_list_runs.__wrapped__()
    return json.dumps(data, ensure_ascii=False, indent=2)


@mcp.resource("gemflow://version")
def version_resource() -> str:
    return json.dumps({
        "version": __version__,
        "python": sys.version.split()[0],
        "mcp_sdk": "v2" if _MCP_V2 else "v1",
    }, ensure_ascii=False, indent=2)


@mcp.resource("gemflow://help")
def help_resource() -> str:
    doc = ROOT / "docs" / "CLI_REDESIGN.md"
    return doc.read_text(encoding="utf-8") if doc.exists() else ""


@mcp.resource("gemflow://defaults")
def defaults_resource() -> str:
    return json.dumps({
        "find_bitscore": 200,
        "pre_draft_evalue": 1e-10,
        "pre_draft_pident": 30.0,
        "pre_draft_qcov": 75.0,
        "pre_draft_scov": 70.0,
        "fill_bcore": 50,
        "threads_ceiling": 16,
    }, ensure_ascii=False, indent=2)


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


@mcp.prompt(description="End-to-end GEM build + validation playbook.")
def build_validate_gem(genome: str, domain: str = "Bacteria",
                       profile: str = "", run_id: str = "") -> str:
    return (
        "Build and validate a genome-scale metabolic model with gemflow:\n"
        f"1. gemflow_run(genome={genome!r}, domain_hint={domain!r}"
        f"{', profile=' + repr(profile) if profile else ''}"
        f"{', run_id=' + repr(run_id) if run_id else ''}, "
        "wait=false) then poll gemflow_status.\n"
        "2. gemflow_revise(run_id, apply=0) to review candidates, then "
        "gemflow_revise(run_id, apply=1).\n"
        "3. gemflow_build(run_id, memote=true).\n"
        "4. gemflow_analyze(run_id); gemflow_report(run_id).\n"
        "5. gemflow_validate(run_id, kind, dataset) against experimental "
        "TSVs; never edit expected values. Every correction needs evidence "
        "(PMID/DOI, eggNOG KO/OG, InterPro accession, or a probe)."
    )


@mcp.prompt(description="SC1:MC3 syntrophy community playbook.")
def sc1_mc3_community(config: str = "") -> str:
    return (
        "Simulate the SC1:MC3 syntrophic community with gemflow:\n"
        "1. Ensure both single-species models exist (gemflow_list_runs).\n"
        f"2. gemflow_community(config={config!r}) for the static shared-lumen"
        " FBA, or use the gemflow CLI '--engine micom' for MICOM.\n"
        "3. Run gemflow dfba for the dynamic time course.\n"
        "4. Report H2/CH4 mass balance and cross-fed metabolites; the 40:60 "
        "ratio from the literature is a validation anchor, not an "
        "optimization target."
    )


def main_run(transport: str = "stdio", host: str = "127.0.0.1",
             port: int = 8766) -> None:
    """Run the server. Kept env-driven for backwards compatibility."""
    if transport == "streamable-http":
        mcp.run(transport="streamable-http", host=host, port=port)
    elif transport == "sse":
        mcp.run(transport="sse", host=host, port=port)
    else:
        mcp.run(transport="stdio")


def self_test() -> dict:
    """Offline self-test: dependencies, tool registration, roots."""
    checks: list[dict] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": str(detail)})

    check("python>=3.9", sys.version_info >= (3, 9), sys.version.split()[0])
    check("mcp_import", True, "v2" if _MCP_V2 else "v1")
    n_tools = 0
    try:
        n_tools = len(list(mcp._tool_manager.list_tools()))
    except Exception:
        pass
    check("tools_registered", n_tools >= 15, f"{n_tools} tools")

    roots = Roots.from_env()
    probe = roots.runs / ".gemflow_selftest"
    try:
        roots.runs.mkdir(parents=True, exist_ok=True)
        probe.write_text("ok", encoding="utf-8")
        writable = probe.exists()
        probe.unlink()
    except Exception as exc:  # pragma: no cover
        writable = False
        check("runs_root_writable", False, f"{type(exc).__name__}: {exc}")
    if writable:
        check("runs_root_writable", True, str(roots.runs))
    check("data_root", roots.data.exists(), str(roots.data))

    return {"ok": all(c["ok"] for c in checks), "version": __version__,
            "checks": checks}


def main() -> None:
    main_run()


if __name__ == "__main__":
    main()
