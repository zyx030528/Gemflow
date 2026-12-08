#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Screen arbitrary substrates on a gemflow model, reusing gemflow's own
substrate_screen (the proven one used by `gemflow analyze`).

Usage (on server, from ~/gemflow-skill):
  python scripts/screen_with_gemflow.py \
    --model ~/gemflow_runs/smx_H8-17A/model.xml \
    --medium ~/gemflow_runs/smx_H8-17A/genome-medium.csv \
    --profile heterotroph_acetate \
    --substrates "cpd00027,cpd00082,cpd00029,cpd00036,cpd01822" \
    --out ~/SMX/H8-17A_screen.tsv
"""
import argparse
import csv
import sys

import cobra


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--medium", default="")
    ap.add_argument("--profile", default="heterotroph_acetate")
    ap.add_argument("--substrates", required=True)
    ap.add_argument("--out", default="screen.tsv")
    a = ap.parse_args()

    from gemflow.core.analysis import substrate_screen
    from gemflow.core.medium import apply_medium_csv
    from gemflow.profiles import load_profile

    model = cobra.io.read_sbml_model(a.model)
    if a.medium:
        apply_medium_csv(model, a.medium)
    prof = load_profile(a.profile)

    cpds = [x.strip() for x in a.substrates.split(",") if x.strip()]
    rows = substrate_screen(
        model, prof,
        substrates=[{"cpd": c, "name": c} for c in cpds],
        preserve_medium=True)

    with open(a.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["substrate", "name", "growth", "feasible"])
        for r in rows:
            w.writerow([r["substrate"], r.get("name", ""),
                        r.get("growth", 0), r.get("feasible", "")])
    n_grow = sum(1 for r in rows if r.get("feasible") == "grows")
    print(f"{n_grow}/{len(rows)} grow -> {a.out}", file=sys.stderr)
    for r in rows:
        print("{:<12} {:>10}  {}".format(r["substrate"],
                                         r.get("growth", 0),
                                         r.get("feasible", "")))


if __name__ == "__main__":
    main()
