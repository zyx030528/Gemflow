#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow research: evidence-gated LLM literature layer.

Pipeline (all deterministic gates, no model edits by the LLM):

  research          Europe PMC official REST search -> LLM extracts facts
                    ONLY from the retrieved abstracts, with PMID + verbatim
                    quote -> literature_facts.json
  verify-citations  Europe PMC official REST: PMID exists? title/abstract
                    consistent with the quote? -> facts_verified.json
  apply-facts       only verified auxotrophy facts -> expected_auxotrophy.tsv

The LLM never edits the model; verified facts feed the deterministic
validate/revise loop like eggNOG/InterPro evidence.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import gemflow_workflow as w

EUROPEPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
PHENOTYPE_QUERIES = {
    "auxotrophy": '{species} AND (TITLE_ABS:auxotroph* OR TITLE_ABS:"amino acid requirement")',
    "substrate": '{species} AND (TITLE_ABS:"carbon source" OR TITLE_ABS:"sole carbon")',
    "essential": '{species} AND TITLE_ABS:"essential genes"',
    "secretion": '{species} AND (TITLE_ABS:secretes OR TITLE_ABS:produces)',
    "growth_rate": '{species} AND TITLE_ABS:"growth rate"',
}


# ---------------------------------------------------------------------------
# official Europe PMC REST (no key required)
# ---------------------------------------------------------------------------

def _open(url: str, timeout: int | None = None):
    timeout = timeout or int(os.environ.get("GEMFLOW_EUPMC_TIMEOUT", "60"))
    req = urllib.request.Request(
        url, headers={"User-Agent": "gemflow/0.2 (mailto:user@example.com)"})
    return urllib.request.urlopen(req, timeout=timeout)


def eupmc_search(query: str, page_size: int = 10,
                 result_type: str = "core") -> list[dict]:
    params = urllib.parse.urlencode({
        "query": query, "format": "json", "pageSize": page_size,
        "resultType": result_type,
    })
    url = f"{EUROPEPMC}/search?{params}"
    with _open(url) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    out = []
    for item in (payload.get("resultList") or {}).get("result") or []:
        out.append({
            "pmid": item.get("pmid") or "",
            "pmcid": item.get("pmcid") or "",
            "title": item.get("title") or "",
            "abstract": (item.get("abstractText") or "").strip(),
            "year": item.get("pubYear") or "",
            "authors": item.get("authorString") or "",
        })
    return out


def eupmc_fetch(pmid: str) -> dict | None:
    params = urllib.parse.urlencode({
        "query": f'EXT_ID:{urllib.parse.quote(str(pmid))} AND SRC:MED',
        "format": "json", "resultType": "core", "pageSize": 1,
    })
    url = f"{EUROPEPMC}/search?{params}"
    try:
        with _open(url) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    results = (payload.get("resultList") or {}).get("result") or []
    if not results:
        return None
    r = results[0]
    return {
        "pmid": r.get("pmid") or "",
        "title": r.get("title") or "",
        "abstract": (r.get("abstractText") or "").strip(),
        "year": r.get("pubYear") or "",
    }


# ---------------------------------------------------------------------------
# LLM call (OpenAI-compatible; DeepSeek by default)
# ---------------------------------------------------------------------------

def _load_key() -> str:
    for var in ("DEEPSEEK_API_KEY", "GEMFLOW_LLM_API_KEY"):
        key = os.environ.get(var, "").strip()
        if key:
            return key
    env_file = Path.home() / ".config" / "gemflow" / "deepseek.env"
    if env_file.exists():
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip().lstrip("\ufeff")
            if line.startswith("export "):
                line = line[len("export "):].strip()
            for var in ("DEEPSEEK_API_KEY", "GEMFLOW_LLM_API_KEY"):
                if line.startswith(var + "="):
                    return (line.split("=", 1)[1].strip()
                            .strip('"').strip("'").strip("\r"))
    return ""


def _llm_json(messages: list[dict], timeout: int | None = None) -> dict:
    key = _load_key()
    if not key:
        raise RuntimeError(
            "no DEEPSEEK_API_KEY; set it or create "
            "~/.config/gemflow/deepseek.env with DEEPSEEK_API_KEY=...")
    url = os.environ.get(
        "GEMFLOW_LLM_URL", "https://api.deepseek.com/v1/chat/completions")
    model = os.environ.get("GEMFLOW_LLM_MODEL", "deepseek-chat")
    timeout = timeout or int(os.environ.get("GEMFLOW_LLM_TIMEOUT", "180"))
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "stream": False,
    }
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        hint = ""
        if exc.code in (401, 403):
            hint = ("  Hint: the API key was rejected (invalid/expired) or "
                    "GEMFLOW_LLM_URL points to a different provider. "
                    "Test the key with curl before retrying.")
        raise RuntimeError(
            f"LLM API call failed ({url}): HTTP {exc.code}.{hint}") from exc
    except Exception as exc:
        raise RuntimeError(
            f"LLM API call failed ({url}): {type(exc).__name__}: {exc}. "
            "Check DEEPSEEK_API_KEY and GEMFLOW_LLM_URL (the server must "
            "be able to reach the LLM endpoint).") from exc
    text = body["choices"][0]["message"]["content"]
    return _parse_json(text)


def _parse_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            return json.loads(m.group(0))
        raise


EXTRACT_PROMPT = """You extract microbial phenotype facts from literature abstracts.

Rules:
1. Only state facts that are EXPLICITLY stated in the abstracts below.
2. Every fact must carry the pmid of the paper it comes from and a verbatim
   quote (exact substring of that abstract).
3. Do not use your own knowledge, do not infer, do not cite papers not listed.
4. Output JSON: {"facts": [{...}]} with fields:
   phenotype: one of auxotrophy|substrate|essential|secretion|growth_rate
   target: the amino acid/substrate/gene/product name (or "" if not applicable)
   statement: one of auxotroph|prototroph|grows|no_growth|essential|nonessential|produces|does_not_produce
   condition: medium/condition text or ""
   value: numeric value for growth_rate (per h) or ""
   pmid: str, quote: verbatim substring, confidence: high|medium
5. If nothing is stated, return {"facts": []}.

Species: {species}
Papers: {papers}"""


def extract_facts(papers: list[dict], species: str,
                  phenotypes: list[str] | None = None) -> list[dict]:
    if not papers:
        return []
    papers_json = json.dumps(papers, ensure_ascii=False)
    # str.format would choke on the JSON braces in the prompt; use replace.
    prompt = (EXTRACT_PROMPT.replace("{species}", species)
              .replace("{papers}", papers_json[:60000]))
    out = _llm_json([{"role": "user", "content": prompt}])
    facts = out.get("facts") or []
    return [f for f in facts if f.get("pmid")]


# ---------------------------------------------------------------------------
# fact store
# ---------------------------------------------------------------------------

def _facts_path(run_id: str) -> Path:
    return w._run_dir(run_id) / "literature_facts.json"


def research(run_id: str, species: str, phenotypes: str = "auxotrophy,substrate,essential",
             max_per_query: int = 10, max_papers: int = 15,
             include_secretion: bool = False, verbose: bool = False) -> dict:
    w._run_dir(run_id)
    wanted = [p.strip() for p in phenotypes.split(",") if p.strip()]
    if include_secretion:
        wanted.append("secretion")
        wanted.append("growth_rate")
    papers, seen, errors = [], set(), []
    for pheno in wanted:
        q = PHENOTYPE_QUERIES.get(pheno)
        if not q:
            continue
        query = q.format(species=species)
        if verbose:
            print(f"[research] Europe PMC query: {query}", flush=True)
        hits = []
        for attempt in range(3):
            try:
                hits = eupmc_search(query, page_size=max_per_query)
                break
            except Exception as exc:
                if verbose:
                    print(f"[research] retry {attempt + 1} after "
                          f"{type(exc).__name__}: {exc}", flush=True)
                time.sleep(2.0 * (attempt + 1))
        if not hits:
            errors.append(f"{pheno}: search failed or empty")
            continue
        for p in hits:
            key = p["pmid"] or p["pmcid"] or p["title"]
            if key in seen:
                continue
            seen.add(key)
            papers.append(p)
        if len(papers) >= max_papers:
            break
        time.sleep(0.3)  # be polite to the official API
    papers = papers[:max_papers]
    # core results sometimes still miss an abstract; fetch it explicitly.
    for p in papers:
        if len(p.get("abstract") or "") < 40 and p.get("pmid"):
            meta = eupmc_fetch(p["pmid"])
            if meta and meta.get("abstract"):
                p["abstract"] = meta["abstract"]
    usable = [p for p in papers if len(p.get("abstract") or "") >= 40]
    if verbose:
        print(f"[research] {len(usable)}/{len(papers)} papers with usable "
              f"abstract", flush=True)
    papers = usable
    if not papers:
        errors.append("no usable abstracts after retrieval")
        record = {"run_id": run_id, "species": species, "phenotypes": wanted,
                  "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                  "n_papers": 0, "papers": [], "facts": [], "errors": errors}
        _facts_path(run_id).write_text(json.dumps(record, ensure_ascii=False,
                                                  indent=2), encoding="utf-8")
        return {"run_id": run_id, "species": species, "n_papers": 0,
                "n_facts": 0, "errors": errors, "facts": [],
                "next_step": "retry with different --species or phenotypes"}
    if verbose:
        print(f"[research] {len(papers)} papers; calling LLM extraction",
              flush=True)
    facts = extract_facts(papers, species)
    record = {
        "run_id": run_id, "species": species, "phenotypes": wanted,
        "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "n_papers": len(papers),
        "papers": papers,
        "facts": facts,
        "errors": errors,
    }
    _facts_path(run_id).write_text(json.dumps(record, ensure_ascii=False,
                                              indent=2), encoding="utf-8")
    return {
        "run_id": run_id, "species": species,
        "n_papers": len(papers), "n_facts": len(facts),
        "errors": errors,
        "facts": facts,
        "next_step": "gemflow verify-citations RUN_ID",
    }


def verify_citations(run_id: str) -> dict:
    path = _facts_path(run_id)
    if not path.exists():
        raise FileNotFoundError(f"{path}; run `gemflow research` first")
    record = json.loads(path.read_text(encoding="utf-8"))
    facts = record.get("facts") or []
    checked = []
    for f in facts:
        pmid = str(f.get("pmid") or "")
        quote = (f.get("quote") or "").strip()
        meta = eupmc_fetch(pmid)
        if meta is None:
            status = "not_found"
        else:
            hay = re.sub(r"\s+", " ", (meta["title"] + " " +
                                       meta["abstract"]).lower())
            needle = re.sub(r"\s+", " ", quote.lower())
            status = "ok" if (not quote or needle[:60] in hay) else "quote_mismatch"
        checked.append({**f, "citation_status": status,
                        "citation_title": (meta or {}).get("title", ""),
                        "citation_year": (meta or {}).get("year", "")})
    verified = [c for c in checked if c["citation_status"] == "ok"]
    out = {
        "run_id": run_id, "n_facts": len(checked), "n_verified": len(verified),
        "n_not_found": sum(1 for c in checked if c["citation_status"] == "not_found"),
        "n_quote_mismatch": sum(1 for c in checked
                                if c["citation_status"] == "quote_mismatch"),
        "facts": checked,
    }
    (w._run_dir(run_id) / "facts_verified.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    out["next_step"] = "gemflow apply-facts RUN_ID (only verified auxotrophy facts are applied)"
    return out


# amino acid name -> SEED cpd (auxotrophy dataset format)
_AA_MAP = {
    "alanine": "cpd00035", "arginine": "cpd00051", "asparagine": "cpd00132",
    "aspartate": "cpd00041", "aspartic acid": "cpd00041", "cysteine": "cpd00084",
    "glutamine": "cpd00053", "glutamate": "cpd00023",
    "glutamic acid": "cpd00023", "glycine": "cpd00033", "histidine": "cpd00119",
    "isoleucine": "cpd00322", "leucine": "cpd00107", "lysine": "cpd00039",
    "methionine": "cpd00060", "phenylalanine": "cpd00066", "proline": "cpd00129",
    "serine": "cpd00054", "threonine": "cpd00161", "tryptophan": "cpd00065",
    "tyrosine": "cpd00069", "valine": "cpd00156",
}


def apply_facts(run_id: str) -> dict:
    vpath = w._run_dir(run_id) / "facts_verified.json"
    if not vpath.exists():
        raise FileNotFoundError(f"{vpath}; run `gemflow verify-citations` first")
    out = json.loads(vpath.read_text(encoding="utf-8"))
    rows, applied, skipped = [], [], []
    for f in out.get("facts") or []:
        if f.get("citation_status") != "ok":
            continue
        if f.get("phenotype") != "auxotrophy":
            skipped.append(f)
            continue
        name = str(f.get("target") or "").strip().lower()
        cpd = _AA_MAP.get(name)
        if not cpd:
            skipped.append(f)
            continue
        expected = 1 if f.get("statement") == "auxotroph" else 0
        rows.append((cpd, expected))
        applied.append({**f, "cpd": cpd, "expected": expected})
    d = w._run_dir(run_id)
    with (d / "expected_auxotrophy.tsv").open("w", encoding="utf-8") as fh:
        fh.write("condition\texpected\n")
        for cpd, exp in rows:
            fh.write(f"{cpd}\t{exp}\n")
    result = {
        "run_id": run_id, "n_applied": len(applied), "n_skipped": len(skipped),
        "dataset": str(d / "expected_auxotrophy.tsv"),
        "applied": applied,
        "next_step": f"gemflow validate {run_id} --kind auxotrophy "
                     f"--dataset {d / 'expected_auxotrophy.tsv'}",
    }
    (d / "facts_applied.json").write_text(json.dumps(
        result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result
