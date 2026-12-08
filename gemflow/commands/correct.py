#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Evidence-driven correction rules for gemflow.

This is the missing Stage 3 layer:
  analysis result + literature facts + annotation evidence
      -> contradiction candidate
      -> rule (R1/R2/R3/R4)
      -> deterministic edit or rebuild action
      -> re-test

Annotation evidence is deliberately source-agnostic. The agent can fill it from
the eggNOG MCP, the InterPro MCP, eggNOG-mapper TSV, or InterProScan TSV.
"""
from __future__ import annotations

import csv
import json
import os
import re
import shutil
import time
from pathlib import Path

import yaml

RULES = {
    "R1_false_negative_substrate": {
        "trigger": "substrate_screen says no_growth, literature says the substrate is used",
        "evidence": "degradation pathway enzyme present in eggNOG/InterPro, or gapseq hit below bitscore",
        "actions": ["retry_find"],
    },
    "R2_false_positive_auxotrophy": {
        "trigger": "auxotrophy_dropone says auxotroph/partial, literature says prototroph",
        "evidence": "biosynthesis pathway enzymes present but missing from the model",
        "actions": ["retry_find", "add_reaction"],
    },
    "R3_false_product": {
        "trigger": "FVA shows obligate export of a product the organism should not make",
        "evidence": "product synthesis genes absent in eggNOG/InterPro, or literature says non-producing",
        "actions": ["seal_exchange", "seal_reaction"],
    },
    "R4_boundary_or_medium": {
        "trigger": "exchange boundary contradicts known physiology (e.g. O2 closed for a facultative aerobe)",
        "evidence": "BacDive/literature oxygen tolerance or substrate requirement",
        "actions": ["set_medium"],
    },
    "R5_annotation_promote": {
        "trigger": "table row is bad_blast/no_blast, but high-confidence eggNOG/InterPro evidence says the enzyme is present",
        "evidence": "high-confidence KO/EC/domain hit with gene or protein id",
        "actions": ["promote_table_row"],
    },
    "R6_annotation_demote": {
        "trigger": "table row is good_blast, but annotation/literature evidence says the enzyme/pathway is absent",
        "evidence": "no KO/EC/domain hit, or literature says the trait is absent",
        "actions": ["demote_table_row"],
    },
    "R12_energy_generating_cycle": {
        "trigger": "model produces ATP/NADH while every exchange is closed (zero net env. flux)",
        "evidence": "loopless FBA (Fritzemeier 2017)",
        "actions": ["detect_egc", "seal_reaction"],
    },
    "R13_duplicate_removal": {
        "trigger": "reactions with identical stoichiometry + same/empty GPR",
        "evidence": "refineGEMs duplicate detection",
        "actions": ["dedupe"],
    },
}

ANNOTATION_COLUMNS = [
    "gene", "ko", "ec", "cog", "pfam", "interpro", "function", "source",
    "confidence", "note", "score", "pident", "qcov", "scov",
    "max_annot_lvl", "seed_ortholog", "og", "kegg_reaction", "kegg_pathway",
]


def _w():
    from gemflow.core import workflow as w
    return w


def _run_dir(run_id: str) -> Path:
    return _w()._run_dir(run_id)


def _annotation_path(run_id: str) -> Path:
    return _run_dir(run_id) / "annotations.tsv"


def _read_tsv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def _write_tsv(path: Path, rows: list[dict], columns: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in columns})


# ---------------------------------------------------------------------------
# annotation evidence
# ---------------------------------------------------------------------------
def save_annotations(run_id: str, records: list[dict], source: str = "manual") -> dict:
    """Persist normalized annotation records, merging by (gene, source, ko, ec)."""
    path = _annotation_path(run_id)
    rows = _read_tsv(path)
    index = {
        (r.get("gene"), r.get("source"), r.get("ko"), r.get("ec")): r
        for r in rows
    }
    added = 0
    for rec in records or []:
        row = {k: rec.get(k, "") for k in ANNOTATION_COLUMNS}
        row["source"] = row.get("source") or source
        key = (row.get("gene"), row.get("source"), row.get("ko"), row.get("ec"))
        if key in index:
            # Re-importing the same annotation updates quality columns instead
            # of silently keeping the old (possibly empty) values.
            old = index[key]
            for k in ANNOTATION_COLUMNS:
                if row.get(k) not in ("", None):
                    old[k] = row[k]
            continue
        rows.append(row)
        index[key] = row
        added += 1
    _write_tsv(path, rows, ANNOTATION_COLUMNS)
    return {"run_id": run_id, "annotations": str(path), "added": added, "total": len(rows)}


def _read_eggnog_hits(path: str) -> dict:
    """Best DIAMOND hit per query from `.emapper.hits` (qseqid is the query).

    eggNOG-mapper writes this file WITHOUT a header, so DictReader would treat
    the first data row as the header and QSEQID/PIDENT would be lost.
    """
    best = {}
    if not path or not Path(path).exists():
        return best
    columns = ["qseqid", "sseqid", "pident", "length", "mismatch", "gapopen",
               "qstart", "qend", "sstart", "send", "evalue", "bitscore",
               "qcovhsp", "scovhsp"]
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = [ln for ln in f if ln.strip()]
        if not lines:
            return best
        has_header = lines[0].split("\t", 1)[0].strip() == "qseqid"
        reader = csv.DictReader(
            lines if has_header else iter(lines),
            fieldnames=None if has_header else columns,
            delimiter="\t",
        )
        for rec in reader:
            q = (rec.get("qseqid") or "").strip()
            if not q:
                continue
            try:
                bits = float(rec.get("bitscore") or 0)
            except ValueError:
                bits = 0.0
            if q not in best or bits > best[q]["_bits"]:
                rec["_bits"] = bits
                best[q] = rec
    return best


def import_eggnog_tsv(run_id: str, tsv_path: str, source: str = "eggnog",
                      hits_path: str = "") -> dict:
    """Import eggNOG-mapper `.emapper.annotations` (+ optional `.emapper.hits`).

    The annotations header starts with `#query`; it must NOT be skipped like a
    comment. Quality columns from the hits file are preserved so pre-draft can
    filter on pident/qcov/evalue instead of EC alone.
    """
    if not hits_path:
        guess = str(tsv_path).replace(".emapper.annotations", ".emapper.hits")
        if Path(guess).exists():
            hits_path = guess
    hits = _read_eggnog_hits(hits_path)
    rows = []
    with open(tsv_path, encoding="utf-8", errors="replace") as f:
        lines = [ln for ln in f
                 if not ln.startswith("#") or ln.startswith("#query")]
        reader = csv.DictReader(lines, delimiter="\t")
        for rec in reader:
            gene = (rec.get("#query") or rec.get("query") or "").strip()
            if not gene:
                continue
            h = hits.get(gene, {})
            ecs = [x.strip() for x in str(rec.get("EC") or "").replace(";", ",").split(",")
                   if x.strip() and x.strip() != "-"]
            kos = [x.strip().replace("ko:", "") for x in str(rec.get("KEGG_ko") or "").split(",")
                   if x.strip()]
            rows.append({
                "gene": gene,
                "ko": ",".join(kos),
                "ec": ",".join(ecs),
                "cog": rec.get("COG_category", ""),
                "pfam": rec.get("PFAMs", ""),
                "interpro": "",
                "function": rec.get("Description", ""),
                "source": source,
                "confidence": rec.get("evalue") or h.get("evalue", ""),
                "note": rec.get("Preferred_name", ""),
                "score": h.get("bitscore") or rec.get("score", ""),
                "pident": h.get("pident", ""),
                "qcov": h.get("qcovhsp", ""),
                "scov": h.get("scovhsp", ""),
                "max_annot_lvl": rec.get("max_annot_lvl", ""),
                "seed_ortholog": rec.get("seed_ortholog", ""),
                "og": rec.get("eggNOG_OGs", ""),
                "kegg_reaction": rec.get("KEGG_Reaction", ""),
                "kegg_pathway": rec.get("KEGG_Pathway", ""),
            })
    return save_annotations(run_id, rows, source)


def import_interpro_tsv(run_id: str, tsv_path: str, source: str = "interpro") -> dict:
    """Import InterProScan TSV (protein, MD5, len, analysis, sig, desc, start, stop, score,
    status, date, InterPro, InterPro description)."""
    rows = []
    with open(tsv_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.strip() or line.startswith("#"):
                continue
            cols = line.rstrip("\n").split("\t")
            if len(cols) < 12:
                continue
            rows.append({
                "gene": cols[0], "ko": "", "ec": "", "cog": "",
                "pfam": cols[4] if cols[3].lower() == "pfam" else "",
                "interpro": cols[11], "function": cols[12] if len(cols) > 12 else cols[5],
                "source": source, "confidence": cols[8], "note": cols[5],
            })
    return save_annotations(run_id, rows, source)


def query_annotations(run_id: str, gene: str = "", ko: str = "", ec: str = "",
                      limit: int = 50) -> dict:
    rows = _read_tsv(_annotation_path(run_id))
    out = []
    for r in rows:
        if gene and gene not in (r.get("gene") or ""):
            continue
        if ko and ko not in (r.get("ko") or ""):
            continue
        if ec and not (r.get("ec") or "").startswith(ec):
            continue
        out.append(r)
        if len(out) >= limit:
            break
    return {"run_id": run_id, "count": len(out), "rows": out}


# ---------------------------------------------------------------------------
# diagnosis
# ---------------------------------------------------------------------------
def _facts(run_id: str) -> dict:
    p = _run_dir(run_id) / "literature_facts.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _analysis(run_id: str) -> dict:
    p = _run_dir(run_id) / "analysis" / "summary.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _fva_rows(run_id: str) -> list[dict]:
    return _read_tsv(_run_dir(run_id) / "analysis" / "fva_exchanges.tsv")


def _name_in_list(target: str, values) -> bool:
    t = (target or "").lower().strip()
    for v in values or []:
        s = str(v).lower().strip()
        if s and (s in t or t in s):
            return True
    return False


def _find_annotation_hits(run_id: str, text: str) -> list[dict]:
    rows = _read_tsv(_annotation_path(run_id))
    t = re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()
    tokens = [w for w in t.split() if len(w) >= 4]
    if not tokens:
        return []
    hits = []
    for r in rows:
        blob = " ".join(str(r.get(k, "")) for k in
                        ("gene", "ko", "ec", "cog", "pfam", "interpro", "function", "note")).lower()
        if any(tok in blob for tok in tokens):
            hits.append(r)
    return hits[:20]


def diagnose(run_id: str) -> dict:
    """Return contradiction candidates with rule IDs and evidence status."""
    facts = _facts(run_id)
    analysis = _analysis(run_id)
    fva = _fva_rows(run_id)
    candidates = []

    sub_rows = analysis.get("substrate_screen") or []
    for row in sub_rows:
        if row.get("feasible") != "no_growth":
            continue
        name = row.get("name", "")
        if _name_in_list(name, facts.get("substrates")):
            candidates.append({
                "rule": "R1_false_negative_substrate",
                "target": row.get("substrate") or name,
                "model": f"substrate_screen: no_growth for {name}",
                "literature": f"literature lists {name} as a usable substrate",
                "annotation_hits": _find_annotation_hits(run_id, name),
                "suggested_action": "retry_find",
                "confidence": "medium",
            })

    aux = (analysis.get("auxotrophy") or {}).get("rows") or []
    aux_text = str(facts.get("auxotrophy", "")).lower()
    prototroph_claim = ("prototroph" in aux_text and
                        not any(x in aux_text for x in
                                ("not prototroph", "do not assume prototroph",
                                 "unknown", "no evidence")))
    if prototroph_claim:
        for row in aux:
            if row.get("auxotroph") is True:
                candidates.append({
                    "rule": "R2_false_positive_auxotrophy",
                    "target": row.get("nutrient") or row.get("cpd") or row.get("name"),
                    "model": f"auxotrophy_dropone: auxotroph for {row.get('name')}",
                    "literature": f"literature says prototrophic: {facts.get('auxotrophy')}",
                    "annotation_hits": _find_annotation_hits(run_id, str(row.get("name", ""))),
                    "suggested_action": "retry_find (lower bitscore) or add missing biosynthesis reaction",
                    "confidence": "medium",
                })

    oxygen = str(facts.get("oxygen", "")).lower()
    o2 = next((r for r in fva if "cpd00007" in r.get("reaction", "")), None)
    oxygen_pref = ("aerobic growth preferred" in oxygen or
                   "obligate aerobe" in oxygen or
                   ("aerobe" in oxygen and "facultative" not in oxygen and "anaerobe" not in oxygen))
    if o2 and oxygen_pref:
        try:
            closed = float(o2.get("min", 0)) == 0.0 and float(o2.get("max", 0)) == 0.0
        except ValueError:
            closed = False
        if closed:
            candidates.append({
                "rule": "R4_boundary_or_medium",
                "target": "cpd00007",
                "model": "FVA: O2 exchange is closed (0,0)",
                "literature": f"oxygen tolerance: {facts.get('oxygen')}",
                "annotation_hits": [],
                "suggested_action": "set_medium O2 (-10,0)",
                "confidence": "high",
            })

    for product in facts.get("not_produced") or []:
        row = next((r for r in fva if _name_in_list(product, [r.get("name", "")])), None)
        if row:
            try:
                exported = float(row.get("min", 0)) > 0
            except ValueError:
                exported = False
            if exported:
                candidates.append({
                    "rule": "R3_false_product",
                    "target": row.get("reaction", ""),
                    "model": f"FVA: obligate export {row.get('name')} ({row.get('min')})",
                    "literature": f"literature says {product} is not produced",
                    "annotation_hits": _find_annotation_hits(run_id, product),
                    "suggested_action": "seal_exchange / seal_reaction",
                    "confidence": "high",
                })

    return {
        "run_id": run_id,
        "n_candidates": len(candidates),
        "candidates": candidates,
        "annotations": str(_annotation_path(run_id)),
        "facts": str(_run_dir(run_id) / "literature_facts.json"),
        "note": "Candidates are hypotheses. Confirm annotation/literature evidence before applying a rule.",
    }


# ---------------------------------------------------------------------------
# apply a rule
# ---------------------------------------------------------------------------
def _archive_outputs(run_id: str) -> Path:
    d = _run_dir(run_id)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    arch = d / f"archive_{stamp}"
    arch.mkdir(exist_ok=True)
    patterns = [
        "stage_*", "gapseq.done", "gapseq.pid", "gapseq.log", "model.xml",
        "model_curated_*.xml", "genome*.tbl", "genome*.RDS", "genome*.csv",
        "genome*.xml", "analysis", "logs",
    ]
    for pat in patterns:
        for p in d.glob(pat):
            if p.name.startswith("archive_"):
                continue
            try:
                shutil.move(str(p), str(arch / p.name))
            except Exception:
                pass
    return arch


def reset_pipeline(run_id: str, bitscore: int | None = None) -> dict:
    """Archive old outputs and put the run back at 'configured' for a rebuild."""
    w = _w()
    state = w._load_state(run_id)
    cfg = state.get("config") or {}
    if bitscore is not None:
        cfg["bitscore"] = int(bitscore)
    arch = _archive_outputs(run_id)
    cfg_path = _run_dir(run_id) / "gapseq_config.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")
    state.update({
        "step": "configured",
        "config": cfg,
        "config_path": str(cfg_path),
        "model_path": None,
        "analysis": None,
        "next_step": "gemflow_start",
    })
    w._save_state(run_id, state)
    return {"run_id": run_id, "archived_to": str(arch), "config": cfg,
            "next_step": "gemflow_start"}


def reset_from_stage(run_id: str, stage: str = "draft") -> dict:
    """Keep find/find-transport outputs, archive draft/medium/fill, reset to start.

    Used after editing an all-Reactions.tbl row (R5/R6): gapseq is re-run from
    draft so the edited status/bitscore is actually consumed.
    """
    if stage != "draft":
        raise ValueError("only reset_from_stage('draft') is supported")
    w = _w()
    d = _run_dir(run_id)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    arch = d / f"archive_{stamp}_from_draft"
    arch.mkdir(exist_ok=True)
    patterns = [
        "stage_pre-draft.*", "stage_draft.*", "stage_medium.*", "stage_fill.*",
        "interactive.pause",
        "genome-draft.*", "genome-medium.csv", "genome.xml",
        "model.xml", "model_curated_*.xml", "gapseq.done", "gapseq.pid",
        "analysis",
    ]
    for pat in patterns:
        for p in d.glob(pat):
            try:
                shutil.move(str(p), str(arch / p.name))
            except Exception:
                pass
    state = w._load_state(run_id)
    state.update({
        "step": "configured",
        "model_path": None,
        "analysis": None,
        "next_step": "gemflow_start",
    })
    w._save_state(run_id, state)
    return {"run_id": run_id, "archived_to": str(arch), "next_step": "gemflow_start"}


def _table_path(run_id: str) -> Path:
    hits = sorted(_run_dir(run_id).glob("*-all-Reactions.tbl"))
    if not hits:
        raise ValueError(f"no *-all-Reactions.tbl in {_run_dir(run_id)}")
    return hits[0]


def table_rule(run_id: str, action: str, match: dict, evidence: str,
               bitscore: float = 200.0, confidence: str = "high") -> dict:
    """Promote/demote a gapseq all-Reactions.tbl row using annotation evidence.

    Promotes `status=bad_blast/no_blast` to `good_blast` and raises `bitscore`
    to at least the requested value; demotes `good_blast` to `bad_blast` and
    sets bitscore=0. The edited table is re-consumed by gapseq draft.
    """
    if not evidence or not str(evidence).strip():
        raise ValueError("R5/R6 require explicit annotation/literature evidence")
    action = (action or "").lower()
    promote = action in ("promote", "promote_table_row", "r5", "r5_annotation_promote")
    demote = action in ("demote", "demote_table_row", "r6", "r6_annotation_demote")
    if not (promote or demote):
        raise ValueError("action must be promote_table_row or demote_table_row")
    if promote and confidence.lower() not in ("high", "very_high"):
        raise ValueError("promote requires confidence=high or very_high")
    if not match:
        raise ValueError("match cannot be empty; use e.g. {'rxn': '...'} or {'ec': '...'}")

    table = _table_path(run_id)
    raw = table.read_text(encoding="utf-8", errors="replace").splitlines()
    header_idx = next((i for i, line in enumerate(raw)
                       if line.strip() and not line.startswith("#")), None)
    if header_idx is None:
        raise ValueError(f"no header in {table}")
    header = raw[header_idx].split("\t")
    unknown = [k for k in match if k not in header]
    if unknown:
        raise ValueError(f"unknown table columns: {unknown}")
    rows = [dict(zip(header, line.split("\t")))
            for line in raw[header_idx + 1:] if line.strip()]
    matched = [r for r in rows
               if all(str(r.get(k, "")) == str(v) for k, v in match.items())]
    if not matched:
        raise ValueError(f"no table row matches {match}")

    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup = table.with_name(table.name + f".bak_{stamp}")
    shutil.copy2(table, backup)

    changes = []
    for row in matched:
        before = {"status": row.get("status", ""), "bitscore": row.get("bitscore", "")}
        if promote:
            row["status"] = "good_blast"
            try:
                old = float(row.get("bitscore") or 0)
            except ValueError:
                old = 0.0
            row["bitscore"] = f"{max(old, float(bitscore)):g}"
        else:
            row["status"] = "bad_blast"
            row["bitscore"] = "0"
        changes.append({"before": before,
                        "after": {"status": row["status"], "bitscore": row["bitscore"]},
                        "rxn": row.get("rxn", ""), "ec": row.get("ec", ""),
                        "qseqid": row.get("qseqid", "")})

    out = raw[:header_idx + 1]
    out.extend("\t".join(r.get(c, "") for c in header) for r in rows)
    table.write_text("\n".join(out) + "\n", encoding="utf-8")
    _log(run_id,
         "R5_annotation_promote" if promote else "R6_annotation_demote",
         "promote_table_row" if promote else "demote_table_row",
         json.dumps(match, ensure_ascii=False),
         f"{evidence} | rows={len(matched)} | table={table.name} | backup={backup.name}")
    res = reset_from_stage(run_id, "draft")
    return {"run_id": run_id, "table": str(table), "backup": str(backup),
            "matched": len(matched), "changes": changes,
            "reset": res, "next_step": "gemflow_start"}


def add_reaction_row(run_id: str, row: dict, evidence: str) -> dict:
    """Append one reaction row to all-Reactions.tbl (R7 add_reaction).

    For reactions absent from the table entirely. Requires rxn + ec + name;
    status defaults to good_blast and bitscore to 200. Backs up the table and
    resets the run to re-run from draft.
    """
    if not evidence or not str(evidence).strip():
        raise ValueError("add_reaction_row requires explicit evidence")
    row = dict(row or {})
    for key in ("rxn", "ec", "name"):
        if not row.get(key):
            raise ValueError(f"row.{key} is required")
    table = _table_path(run_id)
    lines = table.read_text(encoding="utf-8", errors="replace").splitlines()
    comments = [ln for ln in lines if ln.startswith("#")]
    body = [ln for ln in lines if ln.strip() and not ln.startswith("#")]
    if not body:
        raise ValueError(f"no header in {table}")
    fields = body[0].split("\t")
    rows = [dict(zip(fields, ln.split("\t"))) for ln in body[1:]]
    if any((r.get("rxn") or "") == row["rxn"] for r in rows):
        raise ValueError(f"reaction already exists in table: {row['rxn']}")
    new = {k: str(row.get(k, "")) for k in fields}
    new["status"] = row.get("status", "good_blast")
    new["bitscore"] = str(row.get("bitscore", 200))
    backup = table.with_name(table.name + f".bak_add_{time.strftime('%Y%m%d_%H%M%S')}")
    shutil.copy2(table, backup)
    out = comments + ["\t".join(fields)]
    out += ["\t".join(r.get(c, "") for c in fields) for r in rows]
    out.append("\t".join(new.get(c, "") for c in fields))
    table.write_text("\n".join(out) + "\n", encoding="utf-8")
    _log(run_id, "R7_add_reaction", "add_reaction_row", row["rxn"],
         f"{evidence} | table={table.name} | backup={backup.name}")
    res = reset_from_stage(run_id, "draft")
    return {"run_id": run_id, "table": str(table), "backup": str(backup),
            "added": new, "reset": res, "next_step": "gemflow_start"}


def _log(run_id: str, rule: str, action: str, target: str, evidence: str) -> Path:
    p = _run_dir(run_id) / "curation_log.md"
    with p.open("a", encoding="utf-8") as f:
        f.write(
            f"\n## {time.strftime('%Y-%m-%d %H:%M:%S')} — {rule}\n"
            f"- action: `{action}`\n- target: `{target}`\n- evidence: {evidence}\n"
        )
    return p


def apply_rule(run_id: str, rule: str, target: str, evidence: str = "",
               action: str = "", params: dict | None = None) -> dict:
    """Apply one deterministic rule action and log it. Returns next_step."""
    w = _w()
    params = params or {}
    if rule == "R3_false_product":
        if action in ("", "seal_exchange") and params.get("cpd"):
            res = w.curate_run(run_id, [{"op": "seal_exchange", "cpd": params["cpd"]}],
                               rationale=f"R3 false product: {target}", evidence=evidence)
        elif action == "seal_reaction" or params.get("reaction"):
            res = w.curate_run(run_id, [{"op": "seal_reaction", "reaction": params.get("reaction", target)}],
                               rationale=f"R3 false product: {target}", evidence=evidence)
        else:
            raise ValueError("R3 needs params.cpd or params.reaction")
        _log(run_id, rule, action or "seal_exchange", target, evidence)
        return {"rule": rule, "result": res, "next_step": "gemflow_analyze"}

    if rule == "R4_boundary_or_medium":
        cpd = params.get("cpd", target)
        lb = float(params.get("lb", -10.0))
        ub = float(params.get("ub", 0.0))
        res = w.curate_run(run_id, [{"op": "set_medium", "cpd": cpd, "lb": lb, "ub": ub}],
                           rationale=f"R4 boundary: {target}", evidence=evidence)
        _log(run_id, rule, "set_medium", cpd, evidence)
        return {"rule": rule, "result": res, "next_step": "gemflow_analyze"}

    if rule in ("R5_annotation_promote", "R6_annotation_demote"):
        match = params.get("match") or {"rxn": target}
        act = action or ("promote_table_row" if rule.startswith("R5") else "demote_table_row")
        return table_rule(run_id, act, match, evidence,
                          bitscore=float(params.get("bitscore", 200)),
                          confidence=str(params.get("confidence", "high")))

    if rule in ("R1_false_negative_substrate", "R2_false_positive_auxotrophy"):
        if action == "add_reaction":
            raise ValueError("add_reaction needs a reaction template; use retry_find or gemflow_curate manually")
        current = int((_w()._load_state(run_id).get("config") or {}).get("bitscore", 200))
        new_bits = int(params.get("bitscore", max(50, current - 50)))
        res = reset_pipeline(run_id, new_bits)
        _log(run_id, rule, "retry_find", target, f"{evidence} (bitscore {current} -> {new_bits})")
        return {"rule": rule, "result": res, "next_step": "gemflow_start"}

    raise ValueError(f"unknown rule: {rule}")
