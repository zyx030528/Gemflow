#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate whether structural homology rescues sequence-missed (no_ortholog)
proteins. Two modes:

  seq  (default): foldseek easy-search on the WHOLE FASTA directly.
        Foldseek converts each sequence to 3Di internally — no prediction,
        no 400-aa limit, no GPU.  Fastest, works for any length.
  fold          : ESMFold API predict (<=400 aa) then foldseek search.
        More sensitive for short proteins but limited to <=400 aa.

Usage (server):
  python validate_struct_rescue.py \
    --input no_ortholog.faa \
    --foldseek-db ~/foldseek_afdb50 \
    --out rescue.tsv [--mode seq|fold] [--tm-cutoff 0.5] [--dry-run]

DB: for archaeal remote homologs use a LARGE db (AFDB/UniProt50 or ESM Atlas),
    not Swiss-Prot. List what's available with `foldseek databases`.
"""
import argparse
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

ESM_URL = "https://api.esmatlas.com/foldSequence/v1/pdb/"


def read_fasta(path):
    seqs, name, buf = [], None, []
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if line.startswith(">"):
                if name:
                    seqs.append((name, "".join(buf)))
                name = line[1:].split()[0]
                buf = []
            elif line:
                buf.append(line)
    if name:
        seqs.append((name, "".join(buf)))
    return seqs


def esmfold(seq):
    req = urllib.request.Request(ESM_URL, data=seq.encode(), method="POST")
    req.add_header("Content-Type", "text/plain")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                return r.read().decode()
        except urllib.error.HTTPError as e:
            if e.code == 413:
                return None
            time.sleep(5 * (attempt + 1))
        except Exception:
            time.sleep(5 * (attempt + 1))
    return None


def foldseek_seq(fasta_path, db, wd):
    """easy-search on the whole FASTA; returns {query: [ (target, fident, tm, prob) ]}."""
    m8 = os.path.join(wd, "hit.m8")
    tmp = os.path.join(wd, "tmp")
    os.makedirs(wd, exist_ok=True)
    cmd = ["foldseek", "easy-search", fasta_path, db, m8, tmp,
           "--format-output", "query,target,fident,alntmscore,prob"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0 or not os.path.exists(m8):
        return None, (p.stdout + p.stderr)[:400]
    hits = {}
    with open(m8) as fh:
        for line in fh:
            q, t, fi, tm, pr = line.rstrip("\n").split("\t")
            hits.setdefault(q, []).append((t, float(fi), float(tm), float(pr)))
    return hits, ""


def foldseek_one(pdb_path, db, wd):
    m8 = os.path.join(wd, "hit.m8")
    tmp = os.path.join(wd, "tmp")
    os.makedirs(wd, exist_ok=True)
    cmd = ["foldseek", "easy-search", pdb_path, db, m8, tmp,
           "--format-output", "query,target,fident,alntmscore,prob"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0 or not os.path.exists(m8):
        return None, (p.stdout + p.stderr)[:400]
    rows = []
    with open(m8) as fh:
        for line in fh:
            q, t, fi, tm, pr = line.rstrip("\n").split("\t")
            rows.append((t, float(fi), float(tm), float(pr)))
    return rows, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--foldseek-db", required=True)
    ap.add_argument("--out", default="rescue.tsv")
    ap.add_argument("--mode", choices=["seq", "fold"], default="seq")
    ap.add_argument("--tm-cutoff", type=float, default=0.5)
    ap.add_argument("--workdir", default="./struct_tmp")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    seqs = read_fasta(a.input)
    print(f"loaded {len(seqs)} proteins, mode={a.mode}", file=sys.stderr)
    out = open(a.out, "w")
    out.write("gene\tlen\tfoldseek_top\tfident\ttm_score\tprob\tverdict\n")

    if a.mode == "seq":
        if a.dry_run:
            print("dry-run: would run foldseek easy-search on the whole FASTA",
                  file=sys.stderr)
        else:
            hits, err = foldseek_seq(a.input, a.foldseek_db, a.workdir)
            if hits is None:
                print("foldseek error:", err, file=sys.stderr)
                sys.exit(1)
            for name, s in seqs:
                top = hits.get(name)
                if not top:
                    out.write(f"{name}\t{len(s)}\t-\t-\t-\t-\tno_hit\n")
                    continue
                t, fi, tm, pr = top[0]
                verdict = "RESCUED" if tm >= a.tm_cutoff else "weak"
                out.write(f"{name}\t{len(s)}\t{t}\t{fi:.2f}\t{tm:.3f}"
                          f"\t{pr:.2f}\t{verdict}\n")
    else:  # fold
        for name, s in seqs:
            L = len(s)
            if a.dry_run:
                print(f"{name}\t{L}\tskipped(dry-run)", file=sys.stderr)
                continue
            if L > 400:
                out.write(f"{name}\t{L}\t-\t-\t-\t-\ttoolong_gt400\n")
                continue
            print(f"[fold] {name} ({L} aa)", file=sys.stderr)
            pdb = esmfold(s)
            if pdb is None:
                out.write(f"{name}\t{L}\t-\t-\t-\t-\tesmfold_failed\n")
                continue
            wd = os.path.join(a.workdir, name)
            os.makedirs(wd, exist_ok=True)
            p = os.path.join(wd, "q.pdb")
            with open(p, "w") as fh:
                fh.write(pdb)
            rows, err = foldseek_one(p, a.foldseek_db, wd)
            if rows is None:
                out.write(f"{name}\t{L}\t-\t-\t-\t-\tfoldseek_error\n")
                continue
            if not rows:
                out.write(f"{name}\t{L}\t-\t-\t-\t-\tno_hit\n")
                continue
            top = rows[0]
            verdict = "RESCUED" if top[2] >= a.tm_cutoff else "weak"
            out.write(f"{name}\t{L}\t{top[0]}\t{top[1]:.2f}\t{top[2]:.3f}"
                      f"\t{top[3]:.2f}\t{verdict}\n")
            out.flush()
            time.sleep(1)
    out.close()
    print("done ->", a.out, file=sys.stderr)


if __name__ == "__main__":
    main()
