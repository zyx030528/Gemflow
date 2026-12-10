#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow command-line interface (server-friendly, no web app)."""
from __future__ import annotations

import argparse
import json
import os
import sys

from gemflow.core import workflow as w
from gemflow.commands import correct as gc
from gemflow.commands import community as comm


def _json(x):
    print(json.dumps(x, ensure_ascii=False, indent=2, default=str))
    return 0


def build_parser():
    epilog = """\
Quick start
-----------
  gemflow run genome.fna -d Bacteria -e -i -v      # find + annotate, stop
  gemflow revise RUN_ID --rxn-file fixes.txt --apply 1
  gemflow build RUN_ID --medium McA.csv --memote   # draft -> fill -> analyze
  gemflow all genome.fna -e -i --revise --memote   # full auto chain
  gemflow status RUN_ID / logs / cancel

Interactive stages
------------------
  gemflow configure RUN_ID --interactive
  gemflow start RUN_ID
  gemflow status RUN_ID                  # shows the next question
  gemflow continue RUN_ID --answers '{"domain":"Bacteria","bitscore":200}'

Annotation-driven correction (before draft)
-------------------------------------------
  gemflow import-eggnog RUN_ID eggnog.emapper.annotations --hits eggnog.emapper.hits
  gemflow import-interpro RUN_ID interpro.tsv
  gemflow save-annotations RUN_ID --source literature \\
    --records '[{"gene":"...","ec":"...","source":"PMID:..."}]'
  gemflow pre-draft RUN_ID               # report only
  gemflow pre-draft RUN_ID --apply --only-rxn RXN1,RXN2
  gemflow pre-draft RUN_ID --max-evalue 1e-5 --min-pident 20 --min-qcov 50

Post-fill correction
--------------------
  gemflow diagnose RUN_ID
  gemflow curate RUN_ID --operations '[{"op":"set_medium","cpd":"cpd00007","lb":-10,"ub":0}]' \\
    --rationale "aerobic" --evidence "literature"
  gemflow rebuild RUN_ID                 # table change: reset to draft + start
  gemflow analyze RUN_ID
  gemflow report RUN_ID

Community (2+ species)
----------------------
  gemflow community --config consortium.yaml
  gemflow community --model-paths A.xml B.xml --tags a b --medium '{"cpd00027":[-10,0]}'
  gemflow community --run-ids RUN_A RUN_B --tags a b

Parameters
----------
  gapseq build       RUN_ID/gapseq_config.yaml (bitscore, pathways, medium, threads)
  pre-draft quality  --threshold --max-evalue --min-pident --min-qcov --min-scov
  community          consortium.yaml (medium, objective, policies, coupling)

Every model/table edit must carry evidence and is written to curation_log.md.
"""
    short = """\
Examples:
  gemflow run GENOME                 # interactive: defaults + Y/n + key=value
  gemflow init GENOME                # only create a run
  gemflow pre-draft RUN_ID           # annotation audit before draft
  gemflow resume RUN_ID             # answer pauses / keep watching
  gemflow community --config FILE    # 2+ species community

  gemflow <command> -h               # detailed options for one command
  gemflow help                       # full guide
"""
    global FULL_HELP
    FULL_HELP = epilog
    p = argparse.ArgumentParser(
        prog="gemflow",
        description="Genome -> gapseq GEM -> evidence-driven curation -> community",
        epilog=short,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="start a run from a genome")
    s.add_argument("genome")
    s.add_argument("--domain-hint", default="")
    s.add_argument("--run-id", default="", help="default: input file stem")
    s.set_defaults(func=lambda a: _json(w.init_run(a.genome, a.domain_hint, a.run_id)))

    s = sub.add_parser("configure", help="write gapseq_config.yaml")
    s.add_argument("run_id")
    s.add_argument("--domain", default="auto")
    s.add_argument("--profile", default="")
    s.add_argument("--bitscore", type=int, default=200)
    s.add_argument("--pathways", default="all")
    s.add_argument("--medium", default="auto")
    s.add_argument("--threads", type=int, default=0)
    s.add_argument("--auto-promote", action="store_true")
    s.add_argument("--interactive", action="store_true",
                   help="pause after every stage and ask questions")
    s.set_defaults(func=lambda a: _json(w.configure_run(
        a.run_id, a.domain, a.bitscore, a.pathways, a.medium, a.threads,
        a.profile, a.auto_promote, a.interactive)))

    s = sub.add_parser("start", help="start/resume the next stage(s)")
    s.add_argument("run_id")
    s.set_defaults(func=lambda a: _json(w.start_run(a.run_id)))

    s = sub.add_parser("status", help="show stage status, [i/n] progress and log tail")
    s.add_argument("run_id")
    s.add_argument("--lines", type=int, default=30,
                   help="log tail lines to return (default 30)")
    s.add_argument("-v", "--verbose", action="count", default=0,
                   help="-v: 100 log lines; -vv: 300 (detail mode)")
    s.set_defaults(func=lambda a: _json(w.status_run(
        a.run_id, {1: 100, 2: 300}.get(a.verbose, a.lines)
        if a.verbose else a.lines)))

    s = sub.add_parser("cancel", help="terminate a detached gapseq job")
    s.add_argument("run_id")
    s.set_defaults(func=lambda a: _json(w.cancel_run(a.run_id)))

    s = sub.add_parser("continue", help="answer the pending question and run next stage")
    s.add_argument("run_id")
    s.add_argument("--answers", default="{}", help='JSON, e.g. \'{"domain":"Bacteria","bitscore":200}\'')
    s.set_defaults(func=lambda a: _json(w.continue_run(a.run_id, json.loads(a.answers))))

    s = sub.add_parser("analyze", help="run downstream probes")
    s.add_argument("run_id")
    s.add_argument("--analyses", default="",
                   help="comma list; default substrate_screen,auxotrophy_dropone,fva,knockout_essential,thermo")
    s.set_defaults(func=lambda a: _json(w.analyze_run(
        a.run_id, [x.strip() for x in a.analyses.split(",") if x.strip()] or None)))

    s = sub.add_parser("diagnose", help="R1-R7 contradiction candidates")
    s.add_argument("run_id")
    s.set_defaults(func=lambda a: _json(gc.diagnose(a.run_id)))

    s = sub.add_parser("egc", help="R12 detect energy-generating cycles")
    s.add_argument("run_id")
    s.add_argument("--model", default="", help="optional model XML override")
    s.add_argument("--apply", action="store_true")
    s.set_defaults(func=lambda a: _json(
        __import__("gemflow.commands.egc", fromlist=["*"]).egc(a.run_id, a.model, a.apply)))

    s = sub.add_parser("dedupe", help="detect/remove duplicate reactions (R13)")
    s.add_argument("run_id")
    s.add_argument("--model", default="")
    s.add_argument("--apply", action="store_true")
    s.set_defaults(func=lambda a: _json(
        __import__("gemflow.commands.dedupe", fromlist=["*"]).dedupe(a.run_id, a.model, a.apply)))

    s = sub.add_parser("orphan", help="detect orphan/dead-end metabolites (refineGEMs)")
    s.add_argument("run_id")
    s.add_argument("--model", default="")
    s.set_defaults(func=lambda a: _json(
        __import__("gemflow.commands.orphan", fromlist=["*"]).orphan(a.run_id, a.model)))

    s = sub.add_parser("prepare-chem", help="mass/charge balance via MCC (R9)")
    s.add_argument("run_id")
    s.add_argument("--model", default="")
    s.set_defaults(func=lambda a: _json(
        __import__("gemflow.commands.prepare_chem", fromlist=["*"]).prepare_chem(a.run_id, a.model)))

    s = sub.add_parser("prepare-annot-id",
                       help="map ModelSEED IDs to BiGG/KEGG/MetaNetX/ChEBI (R15)")
    s.add_argument("run_id")
    s.add_argument("--model", default="")
    s.add_argument("--apply", action="store_true")
    s.add_argument("--xref-dir", default="", help="default ~/gemflow-data/metanetx")
    s.set_defaults(func=lambda a: _json(
        __import__("gemflow.commands.prepare_annotid", fromlist=["*"]).prepare_annot_id(
            a.run_id, a.model, a.apply, a.xref_dir)))

    s = sub.add_parser("prepare-struct",
                       help="ESMFold structure-rescue candidates (Phase 1)")
    s.add_argument("run_id")
    s.add_argument("--max-genes", type=int, default=100)
    s.add_argument("--max-len", type=int, default=400)
    s.set_defaults(func=lambda a: _json(
        __import__("gemflow.commands.prepare_struct", fromlist=["*"]).prepare_struct(
            a.run_id, a.max_genes, a.max_len)))

    s = sub.add_parser("pre-draft", help="compare table vs annotations before draft")
    s.add_argument("run_id")
    s.add_argument("--apply", action="store_true",
                   help="promote matching bad/no_blast rows now")
    s.add_argument("--threshold", type=float, default=200)
    s.add_argument("--only-rxn", default="", help="comma-separated rxn IDs")
    s.add_argument("--max-evalue", type=float, default=1e-10)
    s.add_argument("--min-pident", type=float, default=30)
    s.add_argument("--min-qcov", type=float, default=75)
    s.add_argument("--min-scov", type=float, default=70)

    def _pre_draft(a):
        from gemflow.commands import pre_draft as pd
        only = {x.strip() for x in a.only_rxn.split(",") if x.strip()} or None
        return _json(pd.run(w._run_dir(a.run_id), 1 if a.apply else 0,
                            a.threshold, only, a.max_evalue,
                            a.min_pident, a.min_qcov, a.min_scov))

    s.set_defaults(func=_pre_draft)

    s = sub.add_parser("import-eggnog", help="import eggNOG-mapper TSV")
    s.add_argument("run_id")
    s.add_argument("tsv")
    s.add_argument("--hits", default="", help="optional .emapper.hits (auto-detected)")
    s.set_defaults(func=lambda a: _json(gc.import_eggnog_tsv(
        a.run_id, a.tsv, hits_path=a.hits)))

    s = sub.add_parser("import-interpro", help="import InterProScan TSV")
    s.add_argument("run_id")
    s.add_argument("tsv")
    s.set_defaults(func=lambda a: _json(gc.import_interpro_tsv(a.run_id, a.tsv)))

    s = sub.add_parser("annotations", help="query annotation evidence")
    s.add_argument("run_id")
    s.add_argument("--gene", default="")
    s.add_argument("--ko", default="")
    s.add_argument("--ec", default="")
    s.set_defaults(func=lambda a: _json(gc.query_annotations(a.run_id, a.gene, a.ko, a.ec)))

    s = sub.add_parser("save-annotations", help="save manual literature/tool evidence")
    s.add_argument("run_id")
    s.add_argument("--records", required=True,
                   help='JSON list, e.g. \'[{"gene":"...","ec":"...","function":"...","source":"PMID:..."}]\'')
    s.add_argument("--source", default="manual")
    def _save_annotations(a):
        records = json.loads(a.records)
        if isinstance(records, dict):
            records = [records]
        return _json(gc.save_annotations(a.run_id, records, a.source))
    s.set_defaults(func=_save_annotations)

    s = sub.add_parser("table-rule", help="R5/R6 promote/demote a gapseq table row")
    s.add_argument("run_id")
    s.add_argument("--action", required=True, choices=["promote_table_row", "demote_table_row"])
    s.add_argument("--match", required=True, help='JSON, e.g. \'{"rxn":"..."}\'')
    s.add_argument("--evidence", required=True)
    s.add_argument("--bitscore", type=float, default=200)
    s.add_argument("--confidence", default="high")
    s.set_defaults(func=lambda a: _json(gc.table_rule(
        a.run_id, a.action, json.loads(a.match), a.evidence, a.bitscore, a.confidence)))

    s = sub.add_parser("curate", help="apply model-level ops (seal reaction / set medium)")
    s.add_argument("run_id")
    s.add_argument("--operations", required=True,
                   help='JSON, e.g. \'[{"op":"set_medium","cpd":"cpd00007","lb":-10,"ub":0}]\'')
    s.add_argument("--rationale", default="")
    s.add_argument("--evidence", required=True)
    s.set_defaults(func=lambda a: _json(w.curate_run(
        a.run_id, json.loads(a.operations), a.rationale, a.evidence)))

    s = sub.add_parser("apply-rule", help="apply R1-R4 with the rule engine")
    s.add_argument("run_id")
    s.add_argument("--rule", required=True)
    s.add_argument("--target", required=True)
    s.add_argument("--evidence", required=True)
    s.add_argument("--action", default="")
    s.add_argument("--params", default="{}")
    s.set_defaults(func=lambda a: _json(gc.apply_rule(
        a.run_id, a.rule, a.target, a.evidence, a.action, json.loads(a.params))))

    s = sub.add_parser("add-reaction", help="R7 append a reaction row")
    s.add_argument("run_id")
    s.add_argument("--row", required=True, help='JSON with rxn/ec/name[/pathway]')
    s.add_argument("--evidence", required=True)
    s.set_defaults(func=lambda a: _json(gc.add_reaction_row(
        a.run_id, json.loads(a.row), a.evidence)))

    s = sub.add_parser("community", help="build and simulate a 2+ species community")
    s.add_argument("--config", default="",
                   help="YAML/JSON consortium config (members + medium + policies)")
    s.add_argument("--run-ids", nargs="+", default=None)
    s.add_argument("--model-paths", nargs="+", default=None,
                   help="bare SBML models; no gemflow run required")
    s.add_argument("--tags", nargs="*", default=None)
    s.add_argument("--medium", default="", help='JSON, e.g. \'{"cpd00027":[-10,0]}\'')
    s.add_argument("--community-id", default="")
    s.add_argument("--fixed-value", type=float, default=0.05)
    s.add_argument("--engine", choices=["native", "micom"], default="native",
                   help="native shared-lumen FBA or MICOM static community FBA")
    s.add_argument("--fraction", type=float, default=None,
                   help="MICOM cooperative tradeoff fraction (optional)")

    def _community(a):
        if a.config:
            return _json(comm.simulate_config(
                a.config, fixed_value=a.fixed_value,
                engine=a.engine, fraction=a.fraction))
        if a.model_paths:
            return _json(comm.simulate_models(
                a.model_paths, a.tags,
                json.loads(a.medium) if a.medium else None,
                community_id=a.community_id, fixed_value=a.fixed_value,
                engine=a.engine, fraction=a.fraction))
        if a.run_ids:
            if a.engine == "micom":
                raise ValueError("micom engine currently needs --config or --model-paths")
            return _json(comm.simulate(
                a.run_ids, a.tags,
                json.loads(a.medium) if a.medium else None,
                community_id=a.community_id, fixed_value=a.fixed_value))
        raise ValueError("provide --config, --run-ids or --model-paths")

    s.set_defaults(func=_community)

    s = sub.add_parser("dfba", help="dynamic FBA for a consortium config")
    s.add_argument("--config", required=True)
    s.add_argument("--time", type=float, default=24.0)
    s.add_argument("--dt", type=float, default=1.0)
    s.add_argument("--substrates", default="",
                   help='JSON, e.g. \'{"cpd00027":10}\' (initial amounts)')

    def _dfba(a):
        return _json(comm.dfba_config(
            a.config, total_time=a.time, dt=a.dt,
            substrates=json.loads(a.substrates) if a.substrates else None))

    s.set_defaults(func=_dfba)

    s = sub.add_parser("report", help="write report.md")
    s.add_argument("run_id")
    s.set_defaults(func=lambda a: _json(w.report_run(a.run_id)))

    s = sub.add_parser("rebuild", help="after a table edit: reset to draft and restart")
    s.add_argument("run_id")
    s.add_argument("--resume", action="store_true",
                   help="after starting, keep polling and ask at each pause")
    s.add_argument("--yes", action="store_true")
    s.add_argument("--poll", type=float, default=30.0)
    s.add_argument("--stop-before", default="")

    def _rebuild(a):
        reset = gc.reset_from_stage(a.run_id, "draft")
        started = w.start_run(a.run_id)
        if a.resume:
            from gemflow.commands import run as gemflow_run
            watched = gemflow_run.watch_run(
                a.run_id, a.yes, poll_interval=a.poll,
                stop_before=a.stop_before)
            return _json({"reset": reset, "start": started, "watch": watched})
        return _json({"reset": reset, "start": started,
                      "next_step": f"gemflow resume {a.run_id}"})

    s.set_defaults(func=_rebuild)

    s = sub.add_parser("resume", help="watch a run and answer every pause interactively")
    s.add_argument("run_id")
    s.add_argument("--yes", action="store_true")
    s.add_argument("--poll", type=float, default=30.0)
    s.add_argument("--stop-before", default="",
                   help="exit when the next question is this stage")

    def _resume(a):
        from gemflow.commands import run as gemflow_run
        return _json(gemflow_run.watch_run(
            a.run_id, a.yes, poll_interval=a.poll,
            stop_before=a.stop_before))

    s.set_defaults(func=_resume)

    s = sub.add_parser("watch", help="poll a detached run and print state changes")
    s.add_argument("run_id")
    s.add_argument("--poll", type=float, default=30.0)
    s.add_argument("-n", "--iterations", type=int, default=0,
                   help="print N live ticks (status + log growth) then exit; 0 = watch until finish")
    s.add_argument("-i", "--interval", type=float, default=5.0)
    s.add_argument("--webhook", default=os.environ.get("GEMFLOW_NOTIFY_WEBHOOK", ""),
                   help="optional JSON webhook on finish/failure/awaiting")

    def _watch(a):
        if a.iterations > 0:
            res = w.watch_run(a.run_id, interval=a.interval,
                              iterations=a.iterations)
            for t in res["ticks"]:
                print(json.dumps(t, ensure_ascii=False), flush=True)
            return _json({"run_id": a.run_id, "n_ticks": res["n_ticks"],
                          "last": res["ticks"][-1] if res["ticks"] else None})
        from gemflow.commands import run as gemflow_run
        return _json(gemflow_run.watch_status(
            a.run_id, poll_interval=a.poll, webhook=a.webhook))

    s.set_defaults(func=_watch)

    s = sub.add_parser("validate", help="score a model against an experimental TSV")
    s.add_argument("run_id")
    s.add_argument("--dataset", required=True,
                   help="TSV with columns condition<TAB>expected")
    s.add_argument("--kind", required=True,
                   choices=["auxotrophy", "substrate", "essential", "growth"])
    s.add_argument("--model", default="", help="optional model XML override")

    def _validate(a):
        from gemflow.commands import validate as gemflow_validate
        return _json(gemflow_validate.validate(
            a.run_id, a.dataset, a.kind, a.model))

    s.set_defaults(func=_validate)

    s = sub.add_parser("review", help="list mismatches and suggest R3/R7 (no auto apply)")
    s.add_argument("run_id")
    s.add_argument("--dataset", required=True)
    s.add_argument("--kind", required=True,
                   choices=["auxotrophy", "substrate", "essential", "growth"])
    s.add_argument("--model", default="")

    def _review(a):
        from gemflow.commands import validate as gemflow_validate
        return _json(gemflow_validate.review(
            a.run_id, a.dataset, a.kind, a.model))

    s.set_defaults(func=_review)

    s = sub.add_parser("calibrate", help="rescale biomass so mu matches a measured growth rate")
    s.add_argument("run_id")
    s.add_argument("--mu", type=float, required=True, help="measured growth rate (1/h)")
    s.add_argument("--model", default="")
    s.add_argument("--medium", default="")

    def _calibrate(a):
        from gemflow.commands import calibrate as gemflow_calibrate
        return _json(gemflow_calibrate.calibrate(
            a.run_id, a.mu, a.model, a.medium))

    s.set_defaults(func=_calibrate)

    s = sub.add_parser("memote", help="run official MEMOTE after fill and store JSON/HTML")
    s.add_argument("run_id")
    s.add_argument("--model", default="")
    s.add_argument("--timeout", type=int, default=900)

    def _memote(a):
        from gemflow.commands import memote as gemflow_memote
        return _json(gemflow_memote.run_memote(a.run_id, a.model, a.timeout))

    s.set_defaults(func=_memote)

    s = sub.add_parser("optimize-corrections",
                       help="greedy minimal reaction edits to improve auxotrophy accuracy")
    s.add_argument("run_id")
    s.add_argument("--dataset", required=True)
    s.add_argument("--kind", default="auxotrophy", choices=["auxotrophy"])
    s.add_argument("--max-edits", type=int, default=8)
    s.add_argument("--model", default="")

    def _optimize(a):
        from gemflow.commands import optimize as gemflow_optimize
        return _json(gemflow_optimize.optimize_corrections(
            a.run_id, a.dataset, a.kind, a.max_edits, a.model))

    s.set_defaults(func=_optimize)

    s = sub.add_parser("compare",
                       help="compare a gemflow model with a manual model under one medium")
    s.add_argument("run_id")
    s.add_argument("--manual", required=True, help="manual SBML model path")
    s.add_argument("--medium", default="", help="override medium CSV")
    s.add_argument("--model", default="", help="override gemflow model")

    def _compare(a):
        from gemflow.commands import compare as gemflow_compare
        return _json(gemflow_compare.compare_models(
            a.run_id, a.manual, a.medium, a.model))

    s.set_defaults(func=_compare)

    s = sub.add_parser("pipeline", help="one-line foreground: init -> gapseq -> analyze")
    s.add_argument("genome")
    s.add_argument("--run-id", default="")
    s.add_argument("--domain-hint", default="")
    s.add_argument("--profile", default="")
    s.add_argument("--bitscore", type=int, default=200)
    s.add_argument("--pathways", default="all")
    s.add_argument("--medium", default="auto")
    s.add_argument("--threads", type=int, default=0)
    s.add_argument("--auto-promote", action="store_true")
    s.add_argument("--no-analyze", action="store_true")
    s.add_argument("--memote", action="store_true")
    s.add_argument("--poll", type=float, default=15.0)

    def _pipeline(a):
        return _json(w.pipeline_run(
            a.genome, domain_hint=a.domain_hint, profile=a.profile,
            bitscore=a.bitscore, pathways=a.pathways, medium=a.medium,
            threads=a.threads, run_id=a.run_id,
            auto_promote=a.auto_promote, analyze=not a.no_analyze,
            memote=a.memote, poll=a.poll))

    s.set_defaults(func=_pipeline)

    s = sub.add_parser("auto", help="one-call: init -> configure -> start -> analyze")
    s.add_argument("genome")
    s.add_argument("--domain-hint", default="")
    s.add_argument("--profile", default="")
    s.add_argument("--bitscore", type=int, default=200)
    s.add_argument("--pathways", default="all")
    s.add_argument("--medium", default="auto")
    s.add_argument("--threads", type=int, default=16)
    s.add_argument("--auto-promote", action="store_true")
    s.add_argument("--auto-analyze", action="store_true",
                   help="keep a watcher thread in this process (only for long-running CLI)")
    s.set_defaults(func=lambda a: _json(w.auto_run(
        a.genome, a.domain_hint, a.profile, a.bitscore, a.pathways,
        a.medium, a.threads, a.auto_promote, a.auto_analyze)))

    s = sub.add_parser("run", help="one-line: find (+optional eggNOG/InterPro) and stop")
    s.add_argument("genome")
    s.add_argument("--run-id", default="")
    s.add_argument("-d", "--domain-hint", default="")
    s.add_argument("-p", "--profile", default="",
                   help="species lifestyle profile, sets medium + redox + expected traits: "
                        "heterotroph_glucose (葡萄糖异养，如 E. coli) | "
                        "methanogen_h2 (H2 产甲烷菌) | "
                        "peptide_fermenter (肽发酵菌); "
                        "omit to auto-suggest from domain")
    s.add_argument("-t", "--threads", type=int, default=0)
    s.add_argument("-b", "--bitscore", type=int, default=200)
    s.add_argument("--pathways", default="all")
    s.add_argument("--medium", default="auto")
    s.add_argument("-e", "--eggnog", action="store_true",
                   help="annotate with official eggNOG-mapper after find")
    s.add_argument("-i", "--interpro", action="store_true",
                   help="annotate with official InterProScan after find")
    s.add_argument("--eggnog-data", default="",
                   help="eggNOG data dir (default: $GEMFLOW_DATA/eggnog)")
    s.add_argument("--interpro-env", default="")
    s.add_argument("--interpro-apps", default="")
    s.add_argument("--stop", choices=["find", "draft", "medium", "fill"],
                   default="find", help="stage to stop after (default find)")
    s.add_argument("-v", "--verbose", action="count", default=0,
                   help="-v info / -vv debug; default: only the final JSON")
    s.add_argument("-q", "--quiet", action="store_true")
    s.add_argument("--poll", type=float, default=10.0)
    s.add_argument("--gapseq-verbose", type=int, default=0, choices=[0, 1, 2],
                   help="gapseq log verbosity for find stages: 0 quiet / 1 info / 2 debug")
    s.add_argument("--detach", action="store_true",
                   help="launch in background and return immediately")

    def _run(a):
        return _json(w.run_one_line(
            a.genome, domain_hint=a.domain_hint, profile=a.profile,
            threads=a.threads, bitscore=a.bitscore, pathways=a.pathways,
            medium=a.medium, run_id=a.run_id, eggnog=a.eggnog,
            interpro=a.interpro, stop=a.stop, verbose=a.verbose,
            poll=a.poll, eggnog_data=a.eggnog_data,
            interpro_env=a.interpro_env, interpro_apps=a.interpro_apps,
            gapseq_verbose=a.gapseq_verbose))

    s.set_defaults(func=_run)

    s = sub.add_parser("revise", help="annotation-driven pre-draft correction")
    s.add_argument("run_id")
    s.add_argument("--rxns", default="", help="comma-separated rxn ids")
    s.add_argument("--rxn-file", default="", help="one rxn/KO/EC/name per line")
    s.add_argument("--apply", type=int, default=0, choices=[0, 1],
                   help="0 report only (default) / 1 apply and draft")
    s.add_argument("--evalue", type=float, default=1e-10)
    s.add_argument("--pident", type=float, default=30.0)
    s.add_argument("--qcov", type=float, default=75.0)
    s.add_argument("--scov", type=float, default=70.0)
    s.add_argument("--threshold", type=float, default=200.0)

    def _revise(a):
        from gemflow.commands import revise as gemflow_revise
        return _json(gemflow_revise.revise(
            a.run_id,
            rxns=[x.strip() for x in a.rxns.split(",") if x.strip()] or None,
            rxn_file=a.rxn_file, apply_level=a.apply, evalue=a.evalue,
            pident=a.pident, qcov=a.qcov, scov=a.scov,
            threshold=a.threshold))

    s.set_defaults(func=_revise)

    s = sub.add_parser("build", help="continue: draft -> medium -> fill -> analyze")
    s.add_argument("run_id")
    s.add_argument("--medium", default="")
    s.add_argument("--memote", action="store_true")
    s.add_argument("--no-analyze", action="store_true")
    s.add_argument("-v", "--verbose", action="count", default=0)
    s.add_argument("--poll", type=float, default=10.0)
    s.add_argument("--detach", action="store_true",
                   help="launch in background and return immediately")

    def _build(a):
        return _json(w.build_run(
            a.run_id, medium=a.medium, memote=a.memote,
            analyze=not a.no_analyze, poll=a.poll, verbose=a.verbose))

    s.set_defaults(func=_build)

    s = sub.add_parser("all", help="full-auto: find -> annotate -> revise -> fill -> analyze")
    s.add_argument("genome")
    s.add_argument("--run-id", default="")
    s.add_argument("-d", "--domain-hint", default="")
    s.add_argument("-p", "--profile", default="",
                   help="species lifestyle profile, sets medium + redox + expected traits: "
                        "heterotroph_glucose (葡萄糖异养，如 E. coli) | "
                        "methanogen_h2 (H2 产甲烷菌) | "
                        "peptide_fermenter (肽发酵菌); "
                        "omit to auto-suggest from domain")
    s.add_argument("-t", "--threads", type=int, default=0)
    s.add_argument("-b", "--bitscore", type=int, default=200)
    s.add_argument("--pathways", default="all")
    s.add_argument("--medium", default="auto")
    s.add_argument("-e", "--eggnog", action="store_true")
    s.add_argument("-i", "--interpro", action="store_true")
    s.add_argument("--eggnog-data", default="")
    s.add_argument("--interpro-env", default="")
    s.add_argument("--interpro-apps", default="")
    s.add_argument("--revise", action="store_true",
                   help="auto-apply evidence-supported corrections")
    s.add_argument("--memote", action="store_true")
    s.add_argument("--community", default="")
    s.add_argument("-v", "--verbose", action="count", default=0)
    s.add_argument("--poll", type=float, default=10.0)
    s.add_argument("--gapseq-verbose", type=int, default=0, choices=[0, 1, 2],
                   help="gapseq log verbosity for find stages: 0 quiet / 1 info / 2 debug")
    s.add_argument("--detach", action="store_true",
                   help="launch in background and return immediately")

    def _all(a):
        return _json(w.all_run(
            a.genome, domain_hint=a.domain_hint, profile=a.profile,
            threads=a.threads, bitscore=a.bitscore, pathways=a.pathways,
            medium=a.medium, run_id=a.run_id, eggnog=a.eggnog,
            interpro=a.interpro, revise=a.revise, memote=a.memote,
            community_config=a.community, verbose=a.verbose, poll=a.poll,
            eggnog_data=a.eggnog_data, interpro_env=a.interpro_env,
            interpro_apps=a.interpro_apps, gapseq_verbose=a.gapseq_verbose))

    s.set_defaults(func=_all)

    s = sub.add_parser("research", help="LLM literature facts via Europe PMC + LLM (no model edits)")
    s.add_argument("run_id")
    s.add_argument("--species", default="",
                   help='species name; omit to resolve from the run genome via NCBI')
    s.add_argument("--phenotypes", default="auxotrophy,substrate,essential")
    s.add_argument("--max-per-query", type=int, default=10)
    s.add_argument("--max-papers", type=int, default=15)
    s.add_argument("--temperature", type=float, default=0.0)
    s.add_argument("--repeats", type=int, default=1,
                   help="LLM sampling repeats for consensus (report variance)")
    s.add_argument("--replace", action="store_true",
                   help="replace previous literature_facts.json instead of merging")
    s.add_argument("--substrates", default="",
                   help="targeted substrate queries, e.g. glucose,acetate,glycerol")
    s.add_argument("-v", "--verbose", action="store_true")

    def _research(a):
        from gemflow.commands import research as gr
        return _json(gr.research(a.run_id, a.species, a.phenotypes,
                                 a.max_per_query, a.max_papers,
                                 verbose=a.verbose,
                                 temperature=a.temperature,
                                 repeats=a.repeats, replace=a.replace,
                                 substrates=a.substrates))

    s.set_defaults(func=_research)

    s = sub.add_parser("verify-citations", help="check fact PMIDs against Europe PMC (existence + quote)")
    s.add_argument("run_id")

    def _verify_citations(a):
        from gemflow.commands import research as gr
        return _json(gr.verify_citations(a.run_id))

    s.set_defaults(func=_verify_citations)

    s = sub.add_parser("apply-facts", help="import verified facts into expected_*.tsv (auxotrophy/substrate/essential)")
    s.add_argument("run_id")
    s.add_argument("--kinds", default="auxotrophy,substrate,essential")
    s.add_argument("--gene-map", default="",
                   help="TSV gene_id<TAB>name for essential facts")
    s.add_argument("--include-hypotheses", action="store_true",
                   help="also apply hypothesis_verified facts (default: no)")

    def _apply_facts(a):
        from gemflow.commands import research as gr
        return _json(gr.apply_facts(
            a.run_id, kinds=a.kinds, gene_map=a.gene_map,
            strict=not a.include_hypotheses))

    s.set_defaults(func=_apply_facts)

    s = sub.add_parser("ablation", help="A/B/C three-layer comparison vs gold")
    s.add_argument("run_id")
    s.add_argument("--kind", required=True,
                   choices=["auxotrophy", "substrate", "essential", "growth"])
    s.add_argument("--dataset", required=True, help="gold TSV (condition<TAB>expected)")
    s.add_argument("--baseline", default="", help="raw gapseq model (default: model.xml)")
    s.add_argument("--curated", default="")
    s.add_argument("--curated-c", default="",
                   help="model after fact-guided curation -> C' accuracy")

    def _ablation(a):
        from gemflow.commands import ablation as gemflow_ablation
        return _json(gemflow_ablation.ablation(
            a.run_id, a.kind, a.dataset, a.baseline, a.curated, a.curated_c))

    s.set_defaults(func=_ablation)

    s = sub.add_parser("gold", help="create a provenance-carrying gold TSV (experimental data only)")
    s.add_argument("run_id")
    s.add_argument("--kind", required=True,
                   choices=["auxotrophy", "substrate", "essential", "growth"])
    s.add_argument("--rows", required=True,
                   help="condition:expected pairs, e.g. cpd00035:0,cpd00041:0")
    s.add_argument("--source", required=True,
                   help="provenance, e.g. 'EcoCyc auxotrophy table'")
    s.add_argument("--out", default="")

    def _gold(a):
        from gemflow.commands import ablation as gemflow_ablation
        return _json(gemflow_ablation.make_gold(
            a.run_id, a.kind, a.rows, a.source, a.out))

    s.set_defaults(func=_gold)

    def _profiles(a):
        from gemflow.profiles import list_profiles, load_profile
        print("Available profiles (use `-p <name>`; omit `-p` to auto-suggest):")
        for name in list_profiles():
            try:
                desc = str(load_profile(name).get("description", "")).strip()
            except Exception:
                desc = ""
            desc = " ".join(desc.split()) or "(no description)"
            print(f"  {name:<22} {desc}")
        return 0

    s = sub.add_parser("profiles", help="list available species profiles")
    s.set_defaults(func=_profiles)

    s = sub.add_parser("rules", help="print R1-R7 table")
    s.set_defaults(func=lambda a: _json(gc.RULES))

    s = sub.add_parser("help", help="print the full usage guide")
    s.set_defaults(func=lambda a: (print(FULL_HELP), 0)[1])

    return p


GROUPED_HELP = """\
gemflow - genome -> gapseq GEM -> evidence-gated curation -> analysis -> community

Common commands (8 you need 90% of the time)
  run       genome -> find tables (+ optional eggNOG/InterPro annotation)
  revise    correct tables with annotation/literature evidence; rerun draft
  build     draft -> medium -> fill -> analyze (add --memote to QC)
  all       run + revise + build + memote + report in one shot
  status    stage status + live [i/n] progress + log tail + next step
  logs      show stage logs
  analyze   substrate / auxotrophy / FVA / knockout / thermodynamics probes
  report    write report.md

Advanced commands (grouped by scenario)
  literature  research verify-citations apply-facts gold ablation
  interactive init configure start continue cancel resume watch pipeline auto
  curation    pre-draft import-eggnog import-interpro save-annotations
              annotations table-rule apply-rule add-reaction curate
              diagnose rebuild optimize-corrections
  validation  validate review compare calibrate memote
  community   community dfba
  misc        rules help

Usage
  gemflow <command> -h    all options for one command
  gemflow help --all      full guide (examples + interactive mode)
  gemflow help            this page
"""


def _spawn_detached(argv):
    """Re-launch this CLI in a new session so the caller can keep typing."""
    import os
    import subprocess
    import time
    from pathlib import Path
    runs = os.environ.get("GEMFLOW_RUNS") or str(Path.cwd() / "runs")
    logdir = Path(runs) / "_logs"
    logdir.mkdir(parents=True, exist_ok=True)
    log = logdir / f"detached_{time.strftime('%Y%m%d_%H%M%S')}.log"
    cmd = [sys.executable, "-u", "-m", "gemflow_cli"] + argv
    fh = open(log, "ab")
    p = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT,
                         start_new_session=True, cwd=os.getcwd(),
                         env=dict(os.environ))
    return {"detached": True, "pid": p.pid, "log": str(log),
            "next_step": "gemflow status RUN_ID (or tail -f the log)"}


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    if argv is None:
        argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help"):
        print(GROUPED_HELP)
        return 0
    if argv[0] == "help":
        if "--all" in argv:
            print(GROUPED_HELP)
            print("\n" + FULL_HELP)
        else:
            print(GROUPED_HELP)
        return 0
    if "--detach" in argv:
        clean = [x for x in argv if x != "--detach"]
        return _json(_spawn_detached(clean))
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except Exception as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False),
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
