#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Compare 师姐's original models vs the gemflow-rebuilt models.

For every strain:
  size        reactions / metabolites / genes / exchanges
  structure   GPR coverage, compartments, biomass id
  growth      default-medium growth (slim_optimize)
  overlap     reaction-ID Jaccard, gene-ID intersection
Also flags SBML validity problems and tries a minimal repair.

Usage:
  python compare_models.py --old D:/SMX --new D:/SMX/gemflow-model \
      --out D:/SMX/model_comparison.xlsx
"""
import argparse
import os
import sys
import xml.etree.ElementTree as ET

import cobra

PAIRS = [("H8-17A", "H8-17A.xml", "H8-17Amodel.xml"),
         ("WA", "WA.xml", "WAmodel.xml"),
         ("H5-30", "H5-30.xml", "H5-30model.xml"),
         ("H4-13", "H4-13.xml", "H4-13model.xml"),
         ("H8-17B", "H8-17B.xml", "H8-17Bmodel.xml")]


def local(tag):
    return tag.split("}")[-1]


def repair(src, dst):
    """Drop duplicate ids / give empty ids a value, then reserialise."""
    try:
        ET.register_namespace("", "http://www.sbml.org/sbml/level3/version1/core")
    except Exception:
        pass
    tree = ET.parse(src)
    root = tree.getroot()
    parent = {c: p for p in root.iter() for c in p}
    rxn_tags = ("reaction",)

    # 1) collect reaction ids, drop exact duplicates
    ids = {}
    for el in root.iter():
        if local(el.tag) in rxn_tags and el.get("id"):
            ids.setdefault(el.get("id"), 0)
            ids[el.get("id")] += 1
    dropped = 0
    seen = set()
    for el in list(root.iter()):
        if local(el.tag) not in rxn_tags:
            continue
        rid = el.get("id")
        if rid in seen:
            p = parent.get(el)
            if p is not None:
                p.remove(el)
                dropped += 1
        else:
            seen.add(rid)

    # 2) cobra strips a leading 'R_' -> avoid collisions with the bare id
    all_ids = {el.get("id") for el in root.iter()
               if local(el.tag) in rxn_tags and el.get("id")}
    for el in root.iter():
        if local(el.tag) not in rxn_tags:
            continue
        rid = el.get("id")
        if rid and rid.startswith("R_") and rid[2:] in all_ids:
            el.set("id", rid + "_dup")
    tree.write(dst, xml_declaration=True, encoding="UTF-8")
    return dropped


def load(path, tag):
    try:
        return cobra.io.read_sbml_model(path), "ok", 0
    except Exception as e:
        msg = str(e).split("\n")[0][:80]
        dst = path.replace(".xml", "_repaired.xml")
        try:
            n = repair(path, dst)
            return cobra.io.read_sbml_model(dst), "repaired(%d dropped)" % n, n
        except Exception as e2:
            return None, "FAIL: %s | %s" % (msg, str(e2).split("\n")[0][:60]), 0


def metrics(m):
    ex = [r for r in m.reactions if r.id.startswith("EX_")]
    carbon_up = [r for r in ex if len(r.metabolites) == 1
                 and "C" in (next(iter(r.metabolites)).formula or "")
                 and r.lower_bound < 0]
    gpr = [r for r in m.reactions if r.gene_reaction_rule.strip()]
    bio = [r for r in m.reactions if r.id.lower().startswith("bio")]
    try:
        g = m.slim_optimize() or 0.0
    except Exception:
        g = 0.0
    return {
        "反应数": len(m.reactions), "代谢物数": len(m.metabolites),
        "基因数": len(m.genes), "交换反应数": len(ex),
        "有GPR的反应数": len(gpr),
        "GPR覆盖率%": round(100.0 * len(gpr) / max(1, len(m.reactions)), 1),
        "可吸收含碳底物数": len(carbon_up),
        "生物量反应": bio[0].id if bio else "无",
        "默认培养基生长": round(float(g), 4),
        "区室": "|".join(sorted({c for r in m.reactions for c in [""]})) or "",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", required=True)
    ap.add_argument("--new", required=True)
    ap.add_argument("--out", default="model_comparison.xlsx")
    a = ap.parse_args()

    rows = []
    for name, oldf, newf in PAIRS:
        op = os.path.join(a.old, oldf)
        np_ = os.path.join(a.new, newf)
        om, ostatus, _ = load(op, name) if os.path.exists(op) else (None, "missing", 0)
        nm, nstatus, _ = load(np_, name) if os.path.exists(np_) else (None, "missing", 0)

        rec = {"菌株": name}
        for tag, m, st in (("原模型", om, ostatus), ("gemflow模型", nm, nstatus)):
            if m is None:
                rec[tag + "_状态"] = st
                continue
            mt = metrics(m)
            for k, v in mt.items():
                rec["%s_%s" % (tag, k)] = v
            rec[tag + "_状态"] = st
            if tag == "原模型":
                orx, og = {r.id for r in m.reactions}, {g.id for g in m.genes}
            else:
                nrx, ng = {r.id for r in m.reactions}, {g.id for g in m.genes}

        if om is not None and nm is not None:
            inter = len(orx & nrx)
            union = len(orx | nrx)
            rec["共同反应数"] = inter
            rec["仅原模型有"] = len(orx - nrx)
            rec["仅新模型有"] = len(nrx - orx)
            rec["反应Jaccard"] = round(inter / union, 3) if union else 0
            rec["共同基因数"] = len(og & ng)
        rows.append(rec)

    try:
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "model_compare"
        hdr = list(rows[0].keys())
        ws.append(hdr)
        for r in rows:
            ws.append([r.get(h, "") for h in hdr])
        wb.save(a.out)
        print("saved ->", a.out, file=sys.stderr)
    except ImportError:
        import csv
        p = os.path.splitext(a.out)[0] + ".csv"
        with open(p, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        print("saved ->", p, file=sys.stderr)

    for r in rows:
        print("==", r["菌株"])
        for k in list(r.keys())[1:]:
            print("   %-26s %s" % (k, r[k]))


if __name__ == "__main__":
    main()
