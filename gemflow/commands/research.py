#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemflow research: evidence-gated LLM literature layer.

Pipeline (all deterministic gates, no model edits by the LLM):

  research          Europe PMC official REST search -> LLM extracts facts
                    ONLY from the retrieved abstracts (pmid + verbatim quote),
                    plus optional 'hypothesis' facts from LLM knowledge that
                    are NOT applied until verified against retrieved papers
                    -> literature_facts.json
  verify-citations  official REST: PMID exists? quote consistent? hypotheses
                    upgraded only when a retrieved paper mentions both the
                    species and the target -> facts_verified.json
  apply-facts       only verified auxotrophy/vitamin facts ->
                    expected_auxotrophy.tsv

Generalization:
  - --species can be omitted: the run's genome accession is resolved to an
    organism name via NCBI eutils (official API);
  - queries try species variants (full name, genus+species) and fall back to
    phenotype-only searches;
  - vitamin/cofactor mapping is built from the model itself (discover_nutrients),
    not a hardcoded list.
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from gemflow.core import workflow as w

EUROPEPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
NCBI_EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

PHENOTYPE_QUERIES = {
    "auxotrophy": 'TITLE_ABS:auxotroph* OR TITLE_ABS:"amino acid requirement"',
    "substrate": 'TITLE_ABS:"carbon source" OR TITLE_ABS:"sole carbon"',
    "essential": 'TITLE_ABS:"essential genes"',
    "secretion": 'TITLE_ABS:secretes OR TITLE_ABS:produces',
    "growth_rate": 'TITLE_ABS:"growth rate"',
}


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

def _open(url: str, timeout: int | None = None):
    timeout = timeout or int(os.environ.get("GEMFLOW_EUPMC_TIMEOUT", "60"))
    req = urllib.request.Request(
        url, headers={"User-Agent": "gemflow/0.2 (mailto:user@example.com)"})
    return urllib.request.urlopen(req, timeout=timeout)


def _get_json(url: str, timeout: int | None = None) -> dict:
    with _open(url, timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def eupmc_search(query: str, page_size: int = 10,
                 result_type: str = "core") -> list[dict]:
    params = urllib.parse.urlencode({
        "query": query, "format": "json", "pageSize": page_size,
        "resultType": result_type,
    })
    payload = _get_json(f"{EUROPEPMC}/search?{params}")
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
    try:
        payload = _get_json(f"{EUROPEPMC}/search?{params}")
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


def ncbi_organism(accession: str) -> str | None:
    """Resolve a genome accession to an organism name via NCBI eutils."""
    try:
        params = urllib.parse.urlencode({
            "db": "assembly", "term": accession, "retmode": "json"})
        payload = _get_json(f"{NCBI_EUTILS}/esearch.fcgi?{params}", timeout=30)
        ids = (payload.get("esearchresult") or {}).get("idlist") or []
        if not ids:
            return None
        params = urllib.parse.urlencode({
            "db": "assembly", "id": ids[0], "retmode": "json"})
        summ = _get_json(f"{NCBI_EUTILS}/esummary.fcgi?{params}", timeout=30)
        doc = (summ.get("result") or {}).get(ids[0], {})
        return doc.get("organism") or doc.get("species_name") or None
    except Exception:
        return None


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


def _llm_json(messages: list[dict], timeout: int | None = None,
              temperature: float = 0.0, seed: int | None = None) -> dict:
    key = _load_key()
    if not key or key in ("sk-...", "sk-xxx") or len(key) < 20:
        raise RuntimeError(
            "no valid DEEPSEEK_API_KEY (found placeholder/empty); set a real "
            "key in ~/.config/gemflow/deepseek.env or DEEPSEEK_API_KEY")
    url = os.environ.get(
        "GEMFLOW_LLM_URL", "https://api.deepseek.com/v1/chat/completions")
    model = os.environ.get("GEMFLOW_LLM_MODEL", "deepseek-chat")
    timeout = timeout or int(os.environ.get("GEMFLOW_LLM_TIMEOUT", "180"))
    payload = {
        "model": model,
        "messages": messages,
        "temperature": float(temperature),
        "response_format": {"type": "json_object"},
        "stream": False,
    }
    if seed is not None:
        payload["seed"] = int(seed)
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
                    "GEMFLOW_LLM_URL points to a different provider.")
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
1. State only facts EXPLICITLY stated in the abstracts below; each must carry
   the pmid of its paper and a verbatim quote (exact substring of that abstract).
2. Additionally you may propose up to 5 hypotheses from your own knowledge:
   set pmid to "" and source to "hypothesis". Hypotheses are NOT facts; the
   pipeline will try to verify them against retrieved literature later.
3. Do not cite papers not listed. Do not invent PMIDs.
4. Classify the biological context in condition_class:
   - "wild_type": statement is about the unmodified species/strain;
   - "mutant": deletion/knockout/mutation/insertion strain;
   - "engineered": overexpression, heterologous pathway, evolved strain,
     riboswitch, synthetic dependency;
   - "co_culture": phenotype only observed in a community/partner context;
   - "other": anything else or unclear.
   Never label a mutant/engineered/co-culture observation as wild_type.
5. For auxotrophy, target MUST be a nutrient (amino acid, vitamin, nucleobase,
   nucleoside, cofactor). A carbon-source utilization defect is phenotype
   "substrate", not auxotrophy.
6. Output JSON: {"facts": [{
   "phenotype": auxotrophy|substrate|essential|secretion|growth_rate,
   "target": name or "amino acids" for the whole set,
   "statement": auxotroph|prototroph|grows|no_growth|essential|nonessential|
                produces|does_not_produce,
   "condition": "", "condition_class": "wild_type|mutant|engineered|co_culture|other",
   "value": "" (numeric for growth_rate),
   "pmid": "", "quote": "", "source": "paper"|"hypothesis",
   "confidence": "high"|"medium"|"low"}]}
7. If nothing is stated and you have no hypotheses, return {"facts": []}.

Species: {species}
Papers: {papers}"""


def extract_facts(papers: list[dict], species: str,
                  temperature: float = 0.0, seed: int | None = None,
                  repeats: int = 1) -> tuple[list[dict], list[str]]:
    if not papers:
        return [], []
    papers_json = json.dumps(papers, ensure_ascii=False)
    prompt = (EXTRACT_PROMPT.replace("{species}", species)
              .replace("{papers}", papers_json[:60000]))
    seen, errors = [], []
    for i in range(max(1, repeats)):
        try:
            out = _llm_json(
                [{"role": "user", "content": prompt}],
                temperature=temperature,
                seed=seed if seed is not None else (i if repeats > 1 else None))
        except Exception as exc:
            errors.append(str(exc))
            continue
        facts = out.get("facts") or []
        seen.extend(f for f in facts if f.get("pmid")
                    or f.get("source") == "hypothesis")
        if repeats == 1:
            break
    if repeats > 1:
        # majority consensus over (phenotype, target, statement, pmid)
        counts: dict[tuple, list] = {}
        for f in seen:
            key = (f.get("phenotype"), f.get("target"), f.get("statement"),
                   f.get("pmid"), f.get("source"))
            counts.setdefault(key, [0, f])[0] += 1
        thr = math.ceil(repeats / 2)
        seen = []
        for cnt, f in counts.values():
            if cnt >= thr:
                f = dict(f)
                f["agreement"] = f"{cnt}/{repeats}"
                seen.append(f)
    return seen, errors


# ---------------------------------------------------------------------------
# fact store
# ---------------------------------------------------------------------------

def _facts_path(run_id: str) -> Path:
    return w._run_dir(run_id) / "literature_facts.json"


def _species_variants(species: str) -> list[str]:
    out, toks = [], [t for t in species.split() if t]
    if toks:
        out.append(" ".join(toks))
    if len(toks) >= 2:
        out.append(" ".join(toks[:2]))
    if len(toks) >= 3 and toks[0].lower() in ("escherichia", "bacillus"):
        out.append(" ".join(toks[:3]))
    return list(dict.fromkeys(out))


def _accession_for_run(run_id: str) -> str:
    """Find a GC[AF]_ accession from state/config/genome_input."""
    d = w._run_dir(run_id)
    cands: list[str] = []
    try:
        st = w._load_state(run_id)
        cands += [st.get("genome_id"), st.get("genome_input")]
    except Exception:
        pass
    cfg = d / "gapseq_config.yaml"
    if cfg.exists():
        try:
            import yaml
            c = yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}
            cands += [c.get("genome_id"), c.get("genome")]
        except Exception:
            pass
    for c in cands:
        s = str(c or "").strip()
        if re.fullmatch(r"GC[AF]_\d+\.\d+", s):
            return s
    return ""


def research(run_id: str, species: str = "", phenotypes: str = "auxotrophy,substrate,essential",
             max_per_query: int = 10, max_papers: int = 15,
             include_secretion: bool = False, verbose: bool = False,
             temperature: float = 0.0, repeats: int = 1,
             replace: bool = False, substrates: str = "") -> dict:
    d = w._run_dir(run_id)
    if not species:
        accession = _accession_for_run(run_id)
        if accession:
            species = ncbi_organism(accession) or ""
            if species and verbose:
                print(f"[research] species resolved from genome "
                      f"{accession}: {species}", flush=True)
        if not species:
            raise ValueError(
                "no species given and the run has no resolvable genome "
                "accession (state/config); pass "
                "--species \"Genus species\" explicitly")
    wanted = [p.strip() for p in phenotypes.split(",") if p.strip()]
    if include_secretion:
        wanted += ["secretion", "growth_rate"]

    papers, seen, errors = [], set(), []
    variants = _species_variants(species)
    substrate_list = [s.strip() for s in substrates.split(",") if s.strip()]
    for pheno in wanted:
        terms = PHENOTYPE_QUERIES.get(pheno)
        if not terms:
            continue
        if pheno == "substrate" and substrate_list:
            # targeted mode: one query per substrate the model likely has
            queries = []
            for sub in substrate_list:
                queries += [f'TITLE_ABS:"{v}" AND TITLE_ABS:"{sub}"'
                            for v in variants]
                queries += [f'"{v}" AND "{sub}"' for v in variants]
        else:
            queries = [f'TITLE_ABS:"{v}" AND ({terms})' for v in variants]
            queries += [f'"{v}" AND ({terms})' for v in variants]
            queries += [terms]  # phenotype-only fallback
        hits: list[dict] = []
        for query in queries:
            if verbose:
                print(f"[research] Europe PMC query: {query}", flush=True)
            got: list[dict] = []
            for attempt in range(3):
                try:
                    got = eupmc_search(query, page_size=max_per_query)
                    break
                except Exception as exc:
                    if verbose:
                        print(f"[research] retry {attempt + 1} after "
                              f"{type(exc).__name__}: {exc}", flush=True)
                    time.sleep(2.0 * (attempt + 1))
            for p in got:
                key = p["pmid"] or p["pmcid"] or p["title"]
                if key not in seen:
                    seen.add(key)
                    hits.append(p)
            if len(hits) >= max_per_query:
                break
        if not hits:
            errors.append(f"{pheno}: no hits for any query variant")
            continue
        papers.extend(hits)
        if len(papers) >= max_papers:
            break
        time.sleep(0.3)  # be polite to the official API
    papers = papers[:max_papers]

    for p in papers:
        if len(p.get("abstract") or "") < 40 and p.get("pmid"):
            meta = eupmc_fetch(p["pmid"])
            if meta and meta.get("abstract"):
                p["abstract"] = meta["abstract"]
    papers = [p for p in papers if len(p.get("abstract") or "") >= 40]
    if verbose:
        print(f"[research] {len(papers)} papers with usable abstract",
              flush=True)
    if not papers:
        record = {"run_id": run_id, "species": species, "phenotypes": wanted,
                  "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                  "n_papers": 0, "papers": [], "facts": [], "errors": errors}
        _facts_path(run_id).write_text(json.dumps(record, ensure_ascii=False,
                                                  indent=2), encoding="utf-8")
        return {"run_id": run_id, "species": species, "n_papers": 0,
                "n_facts": 0, "errors": errors, "facts": [],
                "next_step": "retry with a different species or phenotype"}

    if verbose:
        print("[research] calling LLM extraction", flush=True)
    eff_temperature = float(temperature)
    if repeats > 1 and eff_temperature == 0.0:
        eff_temperature = 0.3
        errors.append("temperature auto-raised to 0.3 (repeats>1 needs "
                      "sampling variance; 0.0 would return identical runs)")
    facts, llm_errors = extract_facts(papers, species,
                                      temperature=eff_temperature,
                                      repeats=repeats)
    errors += llm_errors

    if not replace:
        try:
            old = json.loads(_facts_path(run_id).read_text(encoding="utf-8"))
        except Exception:
            old = {}
        old_facts = old.get("facts") or []
        if old_facts:
            def _key(f):
                return (f.get("phenotype"), f.get("target"),
                        f.get("statement"), f.get("pmid"), f.get("source"))
            merged = {_key(f): f for f in old_facts}
            for f in facts:
                merged.setdefault(_key(f), f)
            facts = list(merged.values())
            wanted = sorted(set((old.get("phenotypes") or []) + wanted))
            if verbose:
                print(f"[research] merged with previous run: "
                      f"{len(facts)} facts total", flush=True)

    def _cls(f) -> str:
        c = str(f.get("condition_class") or "").lower()
        if c:
            return c
        cond = str(f.get("condition") or "")
        return "mutant" if _MUTANT_HINTS.search(cond) else "wild_type"

    cls_counts: dict[str, int] = {}
    for f in facts:
        cls_counts[_cls(f)] = cls_counts.get(_cls(f), 0) + 1
    record = {
        "run_id": run_id, "species": species, "phenotypes": wanted,
        "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "n_papers": len(papers), "papers": papers, "facts": facts,
        "errors": errors, "temperature": eff_temperature, "repeats": repeats,
    }
    _facts_path(run_id).write_text(json.dumps(record, ensure_ascii=False,
                                              indent=2), encoding="utf-8")
    return {
        "run_id": run_id, "species": species,
        "n_papers": len(papers), "n_facts": len(facts),
        "n_paper_facts": sum(1 for f in facts if f.get("pmid")),
        "n_hypotheses": sum(1 for f in facts if not f.get("pmid")),
        "condition_class_counts": cls_counts,
        "temperature": eff_temperature,
        "errors": errors, "facts": facts,
        "next_step": "gemflow verify-citations RUN_ID",
    }


def verify_citations(run_id: str) -> dict:
    path = _facts_path(run_id)
    if not path.exists():
        raise FileNotFoundError(f"{path}; run `gemflow research` first")
    record = json.loads(path.read_text(encoding="utf-8"))
    species = record.get("species") or ""
    facts = record.get("facts") or []
    checked = []
    total = len(facts)
    for i, f in enumerate(facts, 1):
        pmid = str(f.get("pmid") or "")
        quote = (f.get("quote") or "").strip()
        print(f"[verify] {i}/{total} "
              f"{('PMID:' + pmid) if pmid else 'hypothesis'} "
              f"{f.get('target', '')}", file=sys.stderr, flush=True)
        if pmid:
            meta = eupmc_fetch(pmid)
            if meta is None:
                status = "not_found"
                f = {**f, "citation_status": status}
            else:
                hay = re.sub(r"\s+", " ", (meta["title"] + " " +
                                           meta["abstract"]).lower())
                needle = re.sub(r"\s+", " ", quote.lower())
                status = "ok" if (not quote or needle[:60] in hay) \
                    else "quote_mismatch"
                f = {**f, "citation_status": status,
                     "citation_title": meta["title"],
                     "citation_year": meta["year"]}
        else:  # hypothesis: verify a paper mentions species + target
            target = str(f.get("target") or "")
            hits = []
            try:
                hits = eupmc_search(
                    f'TITLE_ABS:"{species}" AND TITLE_ABS:"{target}"',
                    page_size=3)
            except Exception:
                hits = []
            mentions = [h for h in hits
                        if target.lower() in
                        ((h.get("title") or "") + " " +
                         (h.get("abstract") or "")).lower()]
            # direction gate: the abstract must support the claimed statement,
            # not merely co-mention species + target.
            pat = _DIRECTION_HINTS.get(str(f.get("statement") or ""))
            supported = [
                h for h in mentions
                if not pat or re.search(pat, ((h.get("title") or "") + " " +
                                              (h.get("abstract") or "")),
                                        re.I)]
            if supported:
                h = supported[0]
                f = {**f, "pmid": h["pmid"], "quote": "",
                     "citation_status": "ok",
                     "citation_title": h["title"],
                     "citation_year": h["year"],
                     "derived": "hypothesis_verified"}
                status = "ok"
            else:
                status = "direction_unverified" if mentions else "not_found"
                f = {**f, "citation_status": status}
        checked.append(f)
    verified = [c for c in checked if c["citation_status"] == "ok"]
    out = {
        "run_id": run_id, "n_facts": len(checked), "n_verified": len(verified),
        "n_not_found": sum(1 for c in checked if c["citation_status"] == "not_found"),
        "n_quote_mismatch": sum(1 for c in checked
                                if c["citation_status"] == "quote_mismatch"),
        "n_direction_unverified": sum(
            1 for c in checked if c["citation_status"] == "direction_unverified"),
        "facts": checked,
    }
    d = w._run_dir(run_id)
    (d / "facts_verified.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    # human-readable audit table (paper figure 3 material)
    lines = ["# Literature fact audit", "",
             f"- species: {species}", f"- facts: {len(checked)}",
             f"- verified: {len(verified)}", "",
             "| phenotype | target | statement | context | PMID | status | quote |",
             "|---|---|---|---|---|---|---|"]
    for c in checked:
        lines.append(
            f"| {c.get('phenotype','')} | {c.get('target','')} | "
            f"{c.get('statement','')} | {c.get('condition_class') or c.get('condition','')} | "
            f"{c.get('pmid','')} | {c.get('citation_status','')} | "
            f"{(c.get('quote') or '')[:80]} |")
    (d / "facts_audit.md").write_text("\n".join(lines), encoding="utf-8")
    out["audit"] = str(d / "facts_audit.md")
    out["next_step"] = "gemflow apply-facts RUN_ID"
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


def _name_key(s: str) -> str:
    return re.sub(r"\s*\(.*?\)", "", s or "").strip().lower()


def _nutrient_map(run_id: str) -> dict[str, str]:
    """Build name -> cpd from the model itself (vitamins/cofactors/nucleosides)."""
    out: dict[str, str] = {}
    try:
        import cobra
        from gemflow.core.analysis import discover_nutrients
        d = w._run_dir(run_id)
        curated = sorted(d.glob("model_curated_*.xml"))
        path = curated[-1] if curated else d / "model.xml"
        model = cobra.io.read_sbml_model(str(path))
        for item in discover_nutrients(model):
            out[_name_key(item["name"])] = item["cpd"]
            out[item["name"].lower()] = item["cpd"]
    except Exception:
        pass
    return out


_MUTANT_HINTS = re.compile(
    r"delet|knockout|knock-out|mutant|mutation|engineer|overexpress|evolv|"
    r"co-?culture|riboswitch|synthetic|heterolog|Δ|delta|supplement|defici|"
    r"introduc|strain\s+[A-Z0-9]", re.I)

# statement -> regex that a supporting abstract must contain (hypothesis
# verification checks the direction, not just species+target co-mention).
_DIRECTION_HINTS = {
    "auxotroph": r"auxotroph|requir|deficien|depend",
    "prototroph": r"prototroph|synthesi[sz]",
    "grows": r"grow|utiliz|metaboli[sz]",
    "no_growth": r"no growth|cannot|unable",
    "essential": r"essential|required for",
    "nonessential": r"non-?essential|dispensable",
    "produces": r"produc|secret|excret",
    "does_not_produce": r"does not|no\s+\w+\s+produc",
}


def _map_target(name: str, nutrient_map: dict[str, str]) -> list[str]:
    n = (name or "").strip().lower()
    if n in ("amino acids", "amino acid", "all amino acids"):
        return list(dict.fromkeys(_AA_MAP.values()))
    cpd = _AA_MAP.get(n) or nutrient_map.get(_name_key(n)) or nutrient_map.get(n)
    return [cpd] if cpd else []


def _norm_name(s: str, strip_stereo: bool = True) -> str:
    s = (s or "").strip().lower()
    s = re.sub(r"[_\- ]?e0$", "", s)          # compartment suffix
    if strip_stereo:
        s = re.sub(r"^\([rs]\)[-\s]*", "", s)  # (R)- / (S)-
        s = re.sub(r"^(alpha|beta|dl|d|l)[-\s]+", "", s)
    s = re.sub(r"[_\-]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _substrate_map(run_id: str = "") -> dict[str, str]:
    """Build substrate name -> cpd from the default panel AND the model's own
    extracellular exchange names. Exact names win over stereo-stripped ones."""
    exact: dict[str, str] = {}
    fuzzy: dict[str, str] = {}

    def add(name: str, cpd: str) -> None:
        if not name:
            return
        exact.setdefault(_norm_name(name, strip_stereo=False), cpd)
        fuzzy.setdefault(_norm_name(name), cpd)

    try:
        from gemflow.core.medium import substrate_panel
        for item in substrate_panel():
            add(item["name"], item["cpd"])
    except Exception:
        pass
    if run_id:
        try:
            import cobra
            d = w._run_dir(run_id)
            curated = sorted(d.glob("model_curated_*.xml"))
            path = curated[-1] if curated else d / "model.xml"
            model = cobra.io.read_sbml_model(str(path))
            for rxn in model.reactions:
                if not rxn.id.startswith("EX_") or len(rxn.metabolites) != 1:
                    continue
                met = next(iter(rxn.metabolites))
                cpd = met.id.split("_")[0]
                add(met.name or "", cpd)
                add(met.id.split("_")[0], cpd)
        except Exception:
            pass
    out = dict(exact)
    for k, v in fuzzy.items():
        out.setdefault(k, v)
    return out


def _gene_map(run_id: str, gene_map: str) -> dict[str, str]:
    out: dict[str, str] = {}
    d = w._run_dir(run_id)
    path = Path(gene_map).expanduser() if gene_map else d / "gene_map.tsv"
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) >= 2:
            out[parts[1].strip().lower()] = parts[0].strip()
    return out


def apply_facts(run_id: str, strict: bool = True,
                kinds: str = "auxotrophy,substrate,essential",
                gene_map: str = "") -> dict:
    vpath = w._run_dir(run_id) / "facts_verified.json"
    if not vpath.exists():
        raise FileNotFoundError(f"{vpath}; run `gemflow verify-citations` first")
    out = json.loads(vpath.read_text(encoding="utf-8"))
    wanted = [k.strip() for k in kinds.split(",") if k.strip()]
    nutrient_map = _nutrient_map(run_id)
    substrate_map = _substrate_map(run_id)
    gene_id_map = _gene_map(run_id, gene_map)

    datasets: dict[str, dict[str, int]] = {
        "auxotrophy": {}, "substrate": {}, "essential": {}}
    conflicts: set[tuple] = set()
    applied: list[dict] = []
    skipped: list[dict] = []

    def skip(f, reason):
        skipped.append({**f, "skip_reason": reason})

    for f in out.get("facts") or []:
        if f.get("citation_status") != "ok":
            skip(f, "not_verified")
            continue
        if strict and f.get("derived") == "hypothesis_verified":
            skip(f, "hypothesis_only")
            continue
        cls = str(f.get("condition_class") or "").lower()
        cond = str(f.get("condition") or "")
        if cls and cls != "wild_type":
            skip(f, f"condition_class={cls}")
            continue
        if not cls and _MUTANT_HINTS.search(cond):
            skip(f, "mutant_context_keywords")
            continue
        pheno = f.get("phenotype")
        if pheno not in wanted:
            skip(f, "phenotype_not_requested")
            continue
        target = str(f.get("target") or "").strip()
        statement = f.get("statement")

        # --- 证据分级 Tier S/A/B/C ---
        # S: ≥2 个独立 PMID 支撑同一 (表型,目标,方向) + 条件含"唯一碳源/限定培养基"
        # A: 单来源但条件合格
        # B: 条件不完整（无"唯一碳源/限定培养基"字样）→ 只进待审清单，不改模型
        # C: 未验证/假说/非野生型/冲突 → 不入模型
        cond_hints = re.search(
            r"sole (carbon|energy)|minimal|defined medium|chemically defined",
            cond, re.I) is not None
        srcs = {x.get("pmid") for x in out.get("facts") or []
                if x.get("pmid") and x.get("citation_status") == "ok"
                and x.get("phenotype") == f.get("phenotype")
                and str(x.get("target") or "").strip() == target
                and x.get("statement") == statement}
        if not cond_hints:
            tier = "B"
            skip(f, "tier_B_review_only")
            continue
        tier = "S" if len(srcs) >= 2 else "A"

        if pheno == "auxotrophy":
            if statement not in ("auxotroph", "prototroph"):
                skip(f, "bad_statement")
                continue
            targets = _map_target(target, nutrient_map)
            if not targets:
                skip(f, "unmapped_target")
                continue
            if len(targets) > 1 and statement == "auxotroph":
                skip(f, "ambiguous_plural_auxotroph")
                continue
            expected = 1 if statement == "auxotroph" else 0
        elif pheno == "substrate":
            if statement not in ("grows", "no_growth"):
                skip(f, "bad_statement")
                continue
            cpd = (substrate_map.get(_norm_name(target))
                   or substrate_map.get(_name_key(target))
                   or substrate_map.get(target.lower()))
            targets = [cpd] if cpd else []
            if not targets:
                skip(f, "unmapped_target")
                continue
            expected = 1 if statement == "grows" else 0
        elif pheno == "essential":
            if statement not in ("essential", "nonessential"):
                skip(f, "bad_statement")
                continue
            gid = gene_id_map.get(target.lower()) or gene_id_map.get(
                _name_key(target))
            targets = [gid] if gid else []
            if not targets:
                skip(f, "unmapped_target" if gene_id_map
                     else "no_gene_map")
                continue
            expected = 1 if statement == "essential" else 0
        else:
            skip(f, "phenotype_not_applied")
            continue

        for key in targets:
            table = datasets[pheno]
            if key in table and table[key] != expected:
                conflicts.add((pheno, key))
            table[key] = expected
            applied.append({**f, "condition": key, "expected": expected,
                            "dataset_kind": pheno, "tier": tier})

    for pheno, key in conflicts:
        datasets[pheno].pop(key, None)
        applied = [a for a in applied
                   if not (a.get("dataset_kind") == pheno
                           and a.get("condition") == key)]
        skipped.append({"condition": key, "dataset_kind": pheno,
                        "skip_reason": "conflicting_wild_type_facts"})

    d = w._run_dir(run_id)
    files: dict[str, str] = {}
    empty: list[str] = []
    for pheno in wanted:
        path = d / f"expected_{pheno}.tsv"
        with path.open("w", encoding="utf-8") as fh:
            fh.write("condition\texpected\n")
            for key, exp in sorted(datasets[pheno].items()):
                fh.write(f"{key}\t{exp}\n")
        files[pheno] = str(path)
        if not datasets[pheno]:
            empty.append(pheno)

    reason_counts: dict[str, int] = {}
    for s in skipped:
        reason_counts[s["skip_reason"]] = reason_counts.get(s["skip_reason"], 0) + 1
    per_kind = {k: sum(1 for a in applied if a.get("dataset_kind") == k)
                for k in wanted}
    tier_counts = {"S": 0, "A": 0, "B": 0, "C": 0}
    for a in applied:
        tier_counts[a.get("tier", "A")] = tier_counts.get(a.get("tier", "A"), 0) + 1
    tier_b = [s for s in skipped if s.get("skip_reason") == "tier_B_review_only"]
    tier_counts["B"] = len(tier_b)
    tier_counts["C"] = len(skipped) - len(tier_b)
    review_path = d / "review_list.tsv"
    with review_path.open("w", encoding="utf-8") as fh:
        fh.write("phenotype\ttarget\tstatement\tpmid\tcondition\ttier\n")
        for s in tier_b:
            fh.write("\t".join([str(s.get(k, "")) for k in
                                ("phenotype", "target", "statement", "pmid",
                                 "condition")]) + "\tB\n")
    (d / "facts_by_tier.json").write_text(json.dumps(
        {"tier_counts": tier_counts, "review_list": str(review_path)},
        ensure_ascii=False, indent=2), encoding="utf-8")
    result = {
        "run_id": run_id, "n_applied": len(applied),
        "applied_by_kind": per_kind, "tier_counts": tier_counts,
        "review_list": str(review_path),
        "n_skipped": len(skipped), "skipped_by_reason": reason_counts,
        "unmapped_targets": sorted({str(s.get("target") or "")
                                    for s in skipped
                                    if s.get("skip_reason") == "unmapped_target"}),
        "datasets": files, "applied": applied, "skipped": skipped,
        "empty_datasets": empty,
        "next_step": "gemflow validate RUN_ID --kind <kind> --dataset "
                     "<dataset path>",
    }
    (d / "facts_applied.json").write_text(json.dumps(
        result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result
