#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Repair a minimally-broken SBML (stdlib only).

- drops ANY element (reaction/species/compartment/parameter/geneProduct)
  whose id already appeared earlier in the document (keeps the first)
- assigns ids only where the schema requires one (NOT speciesReference)
- validates by loading with cobra

Usage: python repair_sbml.py --in broken.xml --out fixed.xml
"""
import argparse
import sys
import xml.etree.ElementTree as ET

ID_TAGS = {"reaction", "species", "compartment", "parameter", "geneProduct"}
SKIP = {"speciesReference", "modifierSpeciesReference"}


def local(tag):
    return tag.split("}")[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", dest="out", required=True)
    a = ap.parse_args()

    for _, ns in ET.iterparse(a.inp, events=("start-ns",)):
        try:
            ET.register_namespace("", ns[1]) if ns[1].startswith(
                "http://www.sbml.org/sbml") else ET.register_namespace(
                ns[0] or "ns", ns[1])
        except Exception:
            pass

    tree = ET.parse(a.inp)
    root = tree.getroot()
    parent = {c: p for p in root.iter() for c in p}

    dropped = 0
    renamed = 0
    seen = {}
    for el in list(root.iter()):
        tag = local(el.tag)
        if tag in SKIP:
            continue
        if tag in ID_TAGS:
            rid = el.get("id")
            if not rid:
                el.set("id", "%s_auto_%d" % (tag, renamed))
                renamed += 1
                continue
            if rid in seen:
                p = parent.get(el)
                if p is not None:
                    p.remove(el)
                    dropped += 1
                continue
            seen[rid] = el

    tree.write(a.out, xml_declaration=True, encoding="UTF-8")
    print("dropped=%d renamed=%d -> %s" % (dropped, renamed, a.out),
          file=sys.stderr)

    import cobra
    m = cobra.io.read_sbml_model(a.out)
    print("loaded ok: %d rxns, %d mets, growth=%.4f"
          % (len(m.reactions), len(m.metabolites), m.slim_optimize() or 0),
          file=sys.stderr)


if __name__ == "__main__":
    main()
