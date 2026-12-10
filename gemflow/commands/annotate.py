#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Run official eggNOG-mapper / InterProScan and import into gemflow.

This module only invokes the official CLIs (emapper.py / interproscan.sh)
and then normalizes their output into annotations.tsv via gemflow_correct.
No annotation algorithm is reimplemented here.
"""
from __future__ import annotations

import gzip
import json
import os
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

from gemflow.core import workflow as w
from gemflow.commands.correct import import_eggnog_tsv, import_interpro_tsv

EGGNOG_ENV = os.environ.get("GEMFLOW_EGGNOG_ENV", "eggnog")
INTERPRO_ENV = os.environ.get("GEMFLOW_INTERPRO_ENV", "interpro")


def _conda() -> str:
    """Locate conda even when only the env bin is on PATH."""
    exe = shutil.which("conda")
    if exe:
        return exe
    for cand in ("~/miniconda3/bin/conda", "~/miniforge3/bin/conda",
                 "~/anaconda3/bin/conda", "/opt/conda/bin/conda"):
        p = Path(cand).expanduser()
        if p.exists():
            return str(p)
    return "conda"


def _run(cmd: list[str], verbose: int, timeout: int | None = None) -> subprocess.CompletedProcess:
    if verbose >= 2:
        print("[cmd]", " ".join(cmd), flush=True)
    if verbose >= 1:
        # stream to terminal / detached log so progress is visible live
        return subprocess.run(cmd, text=True, timeout=timeout)
    return subprocess.run(cmd, text=True, capture_output=(verbose < 2),
                          timeout=timeout)


def _protein_input(run_id: str) -> tuple[str, str]:
    """Return (path, itype) for annotation input.

    Prefer the protein FASTA gapseq produced; fall back to the genome with
    emapper's official `--itype genome` mode.
    """
    d = w._run_dir(run_id)
    faas = sorted(p for p in d.glob("*.faa*")
                  if "eggnog" not in p.name and "interpro" not in p.name)
    if faas:
        p = faas[0]
        if p.suffix == ".gz":
            plain = d / "proteins.faa"
            if not plain.exists() or plain.stat().st_mtime < p.stat().st_mtime:
                with gzip.open(p, "rt", errors="replace") as fin, \
                        plain.open("w", encoding="utf-8") as fout:
                    shutil.copyfileobj(fin, fout)
            return str(plain), "proteins"
        return str(p), "proteins"
    genome = d / "genome.fna"
    if genome.exists():
        return str(genome), "genome"
    raise FileNotFoundError(f"no protein fasta and no genome in {d}")


def run_eggnog(run_id: str, threads: int = 0, data_dir: str = "",
               verbose: int = 0) -> dict:
    d = w._run_dir(run_id)
    fasta, itype = _protein_input(run_id)
    threads = threads or min(16, max(1, (os.cpu_count() or 4) - 2))
    if not data_dir:
        base = os.environ.get("GEMFLOW_DATA") or str(
            Path.home() / "gemflow-data")
        data_dir = str(Path(base) / "eggnog")
    if not data_dir.rstrip("/").endswith("eggnog"):
        data_dir = data_dir.rstrip("/") + "/eggnog"
    if not Path(data_dir).exists():
        raise FileNotFoundError(
            f"eggNOG data dir not found: {data_dir}; set --eggnog-data or "
            "download the official DB first")

    out_prefix = str(d / "eggnog")
    cmd = [_conda(), "run", "-n", EGGNOG_ENV, "emapper.py",
           "-m", "diamond", "--itype", itype,
           "--data_dir", data_dir,
           "-i", fasta, "-o", out_prefix,
           "--cpu", str(threads)]
    t0 = time.time()
    print(f"[eggnog] starting emapper.py (threads={threads}, "
          f"data={data_dir})", flush=True)
    proc = _run(cmd, verbose)
    print(f"[eggnog] finished rc={proc.returncode} "
          f"elapsed={round(time.time() - t0, 1)}s", flush=True)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-1500:]
        raise RuntimeError(f"emapper.py failed: {tail}")

    ann_tsv = Path(out_prefix + ".emapper.annotations")
    if not ann_tsv.exists():
        raise FileNotFoundError(f"emapper.py produced no {ann_tsv}")
    imported = import_eggnog_tsv(run_id, str(ann_tsv))
    return {
        "tool": "eggNOG-mapper (official CLI)",
        "env": EGGNOG_ENV, "itype": itype, "input": fasta,
        "annotations": str(ann_tsv),
        "records": imported.get("total", imported.get("added")),
        "elapsed_s": round(time.time() - t0, 1),
    }


def run_interpro_api(run_id: str, verbose: int = 0,
                     email: str = "", poll: float = 10.0,
                     timeout: float = 3600.0) -> dict:
    """Run InterProScan via the EBI Job Dispatcher REST API (no local DB).

    Best for small batches (< ~1000 proteins); a whole-genome proteome should
    use the local interproscan.sh instead. Set GEMFLOW_INTERPRO_EMAIL to the
    address the Job Dispatcher should notify (default anonymous).
    """
    d = w._run_dir(run_id)
    fasta, itype = _protein_input(run_id)
    if itype != "proteins":
        raise ValueError("InterProScan needs a protein FASTA")
    fasta_text = Path(fasta).read_text(encoding="utf-8", errors="replace")
    email = email or os.environ.get("GEMFLOW_INTERPRO_EMAIL", "anonymous@example.com")

    base = "https://www.ebi.ac.uk/Tools/services/rest/interproscan5"

    # 1) submit
    data = urllib.parse.urlencode(
        {"email": email, "stype": "p", "sequence": fasta_text}).encode("utf-8")
    req = urllib.request.Request(f"{base}/run", data=data,
                                 headers={"Content-Type":
                                          "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        jobid = json.loads(resp.read().decode("utf-8"))["jobId"]
    if verbose:
        print(f"[interpro] Job Dispatcher job: {jobid}", flush=True)

    # 2) poll status
    t0 = time.time()
    while True:
        if time.time() - t0 > timeout:
            raise RuntimeError(f"InterProScan API timeout ({timeout}s, job {jobid})")
        with urllib.request.urlopen(f"{base}/status/{jobid}", timeout=30) as resp:
            status = resp.read().decode("utf-8").strip()
        if status == "FINISHED":
            break
        if status in ("ERROR", "FAILURE", "NOT_FOUND", "DELETED"):
            raise RuntimeError(f"InterProScan API job {jobid} status: {status}")
        time.sleep(poll)

    # 3) fetch TSV
    with urllib.request.urlopen(f"{base}/result/{jobid}/tsv", timeout=120) as resp:
        tsv = resp.read().decode("utf-8", errors="replace")
    out_tsv = d / "interpro.tsv"
    out_tsv.write_text(tsv, encoding="utf-8")

    imported = import_interpro_tsv(run_id, str(out_tsv))
    return {
        "tool": "InterProScan (Job Dispatcher API)",
        "job": jobid, "input": fasta, "annotations": str(out_tsv),
        "records": imported.get("total", imported.get("added")),
        "elapsed_s": round(time.time() - t0, 1),
    }


def run_interpro(run_id: str, threads: int = 0, apps: str = "",
                 verbose: int = 0) -> dict:
    d = w._run_dir(run_id)
    fasta, itype = _protein_input(run_id)
    if itype != "proteins":
        raise ValueError("InterProScan needs a protein FASTA; gapseq find must "
                         "produce one first (input was a genome and no *.faa "
                         "was found)")
    threads = threads or min(16, max(1, (os.cpu_count() or 4) - 2))

    exe = shutil.which("interproscan.sh") or shutil.which("interproscan")
    if not exe:
        probe = subprocess.run(
            [_conda(), "run", "-n", INTERPRO_ENV, "which", "interproscan.sh"],
            capture_output=True, text=True)
        if probe.returncode != 0:
            print("[interpro] no local InterProScan; using Job Dispatcher API",
                  flush=True)
            return run_interpro_api(run_id, verbose=verbose)
    cmd_prefix: list[str]
    if exe:
        cmd_prefix = [exe]
    else:
        cmd_prefix = [_conda(), "run", "-n", INTERPRO_ENV, "interproscan.sh"]

    out_tsv = str(d / "interpro.tsv")
    cmd = cmd_prefix + ["-i", fasta, "-f", "tsv", "-o", out_tsv,
                        "-cpu", str(threads)]
    if apps:
        cmd += ["-appl", apps]
    t0 = time.time()
    print(f"[interpro] starting interproscan.sh (threads={threads})",
          flush=True)
    proc = _run(cmd, verbose)
    if proc.returncode != 0 or not Path(out_tsv).exists():
        tail = (proc.stderr or proc.stdout or "")[-1500:]
        raise RuntimeError(f"InterProScan failed: {tail}")

    imported = import_interpro_tsv(run_id, out_tsv)
    return {
        "tool": "InterProScan (official CLI)",
        "exe": " ".join(cmd_prefix), "input": fasta,
        "annotations": out_tsv,
        "records": imported.get("total", imported.get("added")),
        "elapsed_s": round(time.time() - t0, 1),
    }
