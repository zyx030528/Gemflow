#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""medium.py — 通用培养基装配引擎。

核心原则：培养基/碳源/电子供体是「菌种知识」，写在 profile 里，
本模块只提供通用装配函数。肽水解通路等特殊通路也只在 profile 显式
要求时才触发（不是默认行为）。

坑（务必保留）：
  * gapseq 建的交换默认「只出不进」，必须按 profile 补摄取方向，否则 μ=0。
  * 每个菌「不产/不代谢」的伪产物（交换）要封死，否则探针跑出假阳性。
"""
import cobra

from .io import find_ex


def apply_medium_csv(model, path, uptake_scale=1.0):
    """Apply a gapseq/experimental medium CSV: compounds,name,maxFlux.

    All extracellular exchanges are closed first, then each CSV compound is
    opened for uptake. This is the correct way to consume gapseq's predicted
    `genome-medium.csv` instead of overwriting it with a profile.
    """
    import csv
    from pathlib import Path

    # close all extracellular exchange reactions, except biomass exchanges
    for rxn in model.reactions:
        if len(rxn.metabolites) != 1:
            continue
        met = next(iter(rxn.metabolites))
        if met.compartment not in ("e0", "e"):
            continue
        if met.id.split("_")[0] == "cpd11416" or rxn.objective_coefficient != 0:
            continue
        # Keep the secretion direction open; closing both directions traps
        # acetate/CO2 and makes the model infeasible.
        rxn.bounds = (0.0, 1000.0)

    opened = []
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            cpd = (row.get("compounds") or row.get("cpd") or "").strip()
            if not cpd:
                continue
            try:
                flux = abs(float(row.get("maxFlux") or row.get("flux") or 0))
            except ValueError:
                continue
            rxn = find_ex(model, cpd)
            if rxn is None:
                continue
            rxn.bounds = (-flux * float(uptake_scale), 1000.0)
            opened.append(cpd)

    # gapseq medium CSVs sometimes omit CO2/other inorganics; keep the
    # standard inorganic set available unless the CSV overrides it.
    for cpd in INORGANIC:
        if cpd in opened:
            continue
        rxn = find_ex(model, cpd)
        if rxn is not None:
            rxn.bounds = (-1000.0, 0.0)
            opened.append(cpd)
    return opened

# 通用无机盐/离子（几乎任何菌都需要的胞外无机物，用于基本培养基）。
INORGANIC = {
    "cpd00001", "cpd00971", "cpd00205", "cpd00099", "cpd00009", "cpd00254",
    "cpd00063", "cpd00030", "cpd10515", "cpd10516", "cpd00034", "cpd00058",
    "cpd00149", "cpd00244", "cpd11574", "cpd15574", "cpd03387", "cpd00048",
    "cpd00239", "cpd00013", "cpd00011", "cpd03424", "cpd00104", "cpd00087",
    "cpd00305", "cpd00133", "cpd00220", "cpd00644", "cpd00215",
}

# 通用肽（寡肽）模型化合物 ID
PEP = "cpd11617"

# 20 种蛋白氨基酸（ModelSEED 化合物 ID）。注意 cpd00052 是 CTP 不是 Asp、
# cpd00023 才是 Glu —— 按 ID 映射氨基酸务必用这张表。
AA20 = ["cpd00035", "cpd00051", "cpd00132", "cpd00041", "cpd00084", "cpd00053",
        "cpd00023", "cpd00033", "cpd00119", "cpd00322", "cpd00107", "cpd00039",
        "cpd00060", "cpd00066", "cpd00129", "cpd00054", "cpd00161", "cpd00065",
        "cpd00069", "cpd00156"]

AA_NAME = {
    "cpd00035": "Ala", "cpd00051": "Arg", "cpd00132": "Asn", "cpd00041": "Asp",
    "cpd00084": "Cys", "cpd00023": "Glu", "cpd00053": "Gln", "cpd00033": "Gly",
    "cpd00119": "His", "cpd00322": "Ile", "cpd00107": "Leu", "cpd00039": "Lys",
    "cpd00060": "Met", "cpd00066": "Phe", "cpd00129": "Pro", "cpd00054": "Ser",
    "cpd00161": "Thr", "cpd00065": "Trp", "cpd00069": "Tyr", "cpd00156": "Val",
}

# 酸水解破坏 Asn/Gln→Asp/Glu，所以 casamino acid 组成里只有 18 种酸稳定 AA；
# Cys 在 comp_full_medium() 里补回。这是「肽发酵」这类用 casamino acid 培养菌的组成。
CAA_WT = {
    "cpd00035": 2.8, "cpd00051": 3.6, "cpd00041": 6.3, "cpd00084": 0.3,
    "cpd00023": 21.1, "cpd00033": 2.2, "cpd00119": 2.7, "cpd00322": 5.6,
    "cpd00107": 8.4, "cpd00039": 7.5, "cpd00060": 2.7, "cpd00066": 4.6,
    "cpd00129": 9.9, "cpd00054": 5.6, "cpd00161": 4.2, "cpd00065": 1.1,
    "cpd00069": 6.1, "cpd00156": 5.0,
}

MW = {
    "cpd00035": 89.1, "cpd00051": 174.2, "cpd00041": 133.1, "cpd00084": 121.2,
    "cpd00023": 147.1, "cpd00033": 75.1, "cpd00119": 155.2, "cpd00322": 131.2,
    "cpd00107": 131.2, "cpd00039": 146.2, "cpd00060": 149.2, "cpd00066": 165.2,
    "cpd00129": 115.1, "cpd00054": 105.1, "cpd00161": 119.1, "cpd00065": 204.2,
    "cpd00069": 181.2, "cpd00156": 117.1,
}

# 营养缺陷探针的「文献常用营养物」清单（按胞外代谢物名字精确匹配，避免硬编码 cpd ID 出错）。
# 值 = (类别, 显示名)。这些是微生物「定义培养基」里除 20 种 AA 之外常补的物质：
# 维生素/辅因子 + 核碱基 + 核苷。
NUTRIENT_NAMES = {
    # —— 维生素 / 辅因子 ——
    "thiamin": ("vitamin", "Thiamin (B1)"),
    "thiamine": ("vitamin", "Thiamin (B1)"),
    "riboflavin": ("vitamin", "Riboflavin (B2)"),
    "niacin": ("vitamin", "Niacin (B3)"),
    "nicotinate": ("vitamin", "Nicotinate (B3)"),
    "nicotinamide": ("vitamin", "Nicotinamide (B3)"),
    "pantothenate": ("vitamin", "Pantothenate (B5)"),
    "pyridoxal": ("vitamin", "Pyridoxal (B6)"),
    "pyridoxine": ("vitamin", "Pyridoxine (B6)"),
    "pyridoxamine": ("vitamin", "Pyridoxamine (B6)"),
    "biotin": ("vitamin", "Biotin (B7)"),
    "folate": ("vitamin", "Folate (B9)"),
    "cobalamin": ("vitamin", "Cobalamin (B12)"),
    "lipoate": ("vitamin", "Lipoate"),
    "lipoic acid": ("vitamin", "Lipoate"),
    # —— 核碱基 ——
    "adenine": ("nucleobase", "Adenine"),
    "guanine": ("nucleobase", "Guanine"),
    "cytosine": ("nucleobase", "Cytosine"),
    "uracil": ("nucleobase", "Uracil"),
    "thymine": ("nucleobase", "Thymine"),
    # —— 核苷 ——
    "adenosine": ("nucleoside", "Adenosine"),
    "guanosine": ("nucleoside", "Guanosine"),
    "cytidine": ("nucleoside", "Cytidine"),
    "uridine": ("nucleoside", "Uridine"),
    "thymidine": ("nucleoside", "Thymidine"),
    # —— 其它常见辅因子 ——
    "coenzyme a": ("cofactor", "Coenzyme A"),
    "protoheme": ("cofactor", "Protoheme"),
    "heme": ("cofactor", "Heme"),
}


def base_medium(model, inorganics=INORGANIC):
    """通用基本培养基：封所有交换为「只出不进」，开放无机物摄取。"""
    for rxn in model.reactions:
        if rxn.id.startswith("EX_"):
            rxn.bounds = (0.0, 1000.0)
    for cpd in inorganics:
        r = find_ex(model, cpd)
        if r:
            r.lower_bound = -1000.0
    return model


def apply_profile(model, profile, with_uptake=True, with_pathway=True):
    """按 profile 装配模型。返回 (model, bio1)。

    profile 字段（都是可选的）：
      seal_exchange   [cpd]     封死的交换（伪产物，如 SC1 的甲烷）
      seal_reactions  [rxn_id]  封死的反应（已知伪反应）
      peptide_pathway bool      是否加肽水解通路（仅肽发酵菌）
      uptake          [{cpd, lb, ub}]  碳/能源摄取方向
    """
    model = base_medium(model)

    for cpd in profile.medium("seal_exchange", []):
        r = find_ex(model, cpd)
        if r:
            r.bounds = (0.0, 0.0)
    for rid in profile.medium("seal_reactions", []):
        if rid in model.reactions:
            model.reactions.get_by_id(rid).bounds = (0.0, 0.0)

    if with_pathway and profile.medium("peptide_pathway", False):
        comp = comp_full_medium()
        add_peptide_pathway(model, comp=comp)

    if with_uptake:
        for u in profile.medium("uptake", []):
            r = find_ex(model, u["cpd"])
            if r:
                r.bounds = (u.get("lb", -10.0), u.get("ub", 0.0))

    bio = model.reactions.get_by_id("bio1")
    return model, bio


def comp_full_medium():
    """casamino acid 完整氨基酸摩尔组成（Cys 补回）。"""
    wt = dict(CAA_WT)
    wt["cpd00084"] = 1.5  # Cys 补回完整蛋白氨基酸
    tot = sum(w / MW[c] for c, w in wt.items())
    frac = {c: (w / MW[c]) / tot for c, w in wt.items()}
    for aa in AA20:
        frac.setdefault(aa, 0.0)
    return frac


def add_peptide_pathway(m, comp=None, atp_transport=True, permissive_hydrolysis=True):
    """给模型加通用肽摄取 + 水解通路（仅肽发酵菌需要）。

    加：肽交换、肽转运(ATP 驱动)、肽水解成氨基酸、各氨基酸胞内→胞外外排。
    comp 为肽水解出的氨基酸摩尔组成（默认 casamino acid）。

    permissive_hydrolysis=True（默认）时，把「寡肽」当作通用肽池：每个 AA 以
    系数 1.0 独立可得。原因：ModelSEED cpd11617 有固定化学式，按元素平衡拆出的
    固定小数 AA 组成（且缺 Asn/Gln）会让模型碳骨架不足 → 肽上生长被误判为 0
    （假阴性）。peptone/casamino 的真实底物是多种肽的混合物，任一 AA 都应独立
    可得。置 False 恢复旧的固定组成（严格质量平衡）。
    """
    if comp is None:
        comp = comp_full_medium()

    # 幂等：模型里已加过肽通路就跳过（避免重复加刷屏/污染）
    if ("EX_" + PEP + "_e0" in m.reactions
            or "rxn_peptide_hydrolysis_fix" in m.reactions):
        return None, None

    pep_e = cobra.Metabolite(PEP + "_e0", name="Oligopeptide (generic)", compartment="e0")
    pep_c = cobra.Metabolite(PEP + "_c0", name="Oligopeptide (generic)", compartment="c0")

    ex = cobra.Reaction("EX_" + PEP + "_e0")
    ex.name = "Oligopeptide exchange"
    ex.add_metabolites({pep_e: -1.0})
    ex.bounds = (0.0, 1000.0)

    tr = cobra.Reaction("rxn_oligopeptide_transport_fix")
    tr.name = "oligopeptide-transporting ATPase [fix]"
    if atp_transport:
        tr.add_metabolites({
            pep_e: -1.0, m.metabolites.get_by_id("cpd00002_c0"): -0.5,
            m.metabolites.get_by_id("cpd00001_c0"): -0.5,
            pep_c: 1.0, m.metabolites.get_by_id("cpd00008_c0"): 0.5,
            m.metabolites.get_by_id("cpd00009_c0"): 0.5,
            m.metabolites.get_by_id("cpd00067_c0"): 0.5,
        })
    else:
        tr.add_metabolites({pep_e: -1.0, pep_c: 1.0})
    tr.bounds = (0.0, 1000.0)

    hyd = cobra.Reaction("rxn_peptide_hydrolysis_fix")
    hyd.name = "oligopeptidase (generic peptide -> amino acids) [fix]"
    stoich = {pep_c: -1.0}
    if permissive_hydrolysis:
        for aa in AA20:
            mid = aa + "_c0"
            if mid in m.metabolites:
                stoich[m.metabolites.get_by_id(mid)] = 1.0
    else:
        for aa, f in comp.items():
            stoich[m.metabolites.get_by_id(aa + "_c0")] = f
    hyd.add_metabolites(stoich)
    hyd.bounds = (0.0, 1000.0)

    m.add_reactions([ex, tr, hyd])

    for aa in AA20:
        eff = cobra.Reaction("rxn_aa_efflux_%s_fix" % aa)
        eff.name = "amino acid efflux [fix]"
        eff.add_metabolites({m.metabolites.get_by_id(aa + "_c0"): -1.0,
                             m.metabolites.get_by_id(aa + "_e0"): 1.0})
        eff.bounds = (0.0, 1000.0)
        m.add_reactions([eff])

    return pep_c, tr


def substrate_panel():
    """通用底物筛选面板（菌种无关的常见碳/能源候选）。

    返回 [{cpd, name}]。具体菌的底物应在其 profile.substrates_to_test 里覆盖；
    这里只是任何异养菌都值得试一遍的默认面板。
    """
    panel = [
        ("cpd00027", "D-Glucose"),
        ("cpd00108", "D-Galactose"),
        ("cpd00082", "D-Fructose"),
        ("cpd00138", "D-Mannose"),
        ("cpd00029", "Acetate"),
        ("cpd00129", "L-Proline"),
        ("cpd00041", "L-Aspartate"),
        ("cpd00023", "L-Glutamate"),
        ("cpd00033", "Glycine"),
        ("cpd00051", "L-Arginine"),
        ("cpd00107", "L-Leucine"),
        ("cpd00156", "L-Valine"),
        ("cpd00053", "L-Glutamine"),
        ("cpd00035", "L-Alanine"),
        ("cpd00154", "D-Xylose"),
        ("cpd00100", "Glycerol"),
        ("cpd00036", "Succinate"),
        ("cpd00065", "L-Tryptophan"),
        ("cpd11617", "Oligopeptide (generic)"),
        # —— 扩展面板（cpd ID 已在本项目 E. coli 模型中核实）——
        ("cpd00159", "L-Lactate"),
        ("cpd00221", "D-Lactate"),
        ("cpd00208", "Lactose"),
        ("cpd01354", "beta-Lactose"),
        ("cpd00280", "D-Galacturonate"),
        ("cpd00653", "D-Galactonate"),
        ("cpd00453", "1,2-Propanediol"),
        ("cpd01861", "(R)-1,2-Propanediol"),
        ("cpd01618", "1,3-Propanediol"),
        ("cpd22614", "Sulfoquinovose"),
        ("cpd00020", "Pyruvate"),
        ("cpd00047", "Formate"),
        ("cpd00363", "Ethanol"),
    ]
    # 去重
    seen, out = set(), []
    for cpd, name in panel:
        if cpd not in seen:
            seen.add(cpd)
            out.append({"cpd": cpd, "name": name})
    return out


# ---------- 向后兼容（旧 SC1/MC3 专用装配，改走 profile） ----------
def _load_profile(name):
    from gemflow.profiles import load_profile
    return load_profile(name)


def setup_sc1(model):
    """旧接口：SC1 肽发酵（= peptide_fermenter profile）。"""
    p = _load_profile("peptide_fermenter")
    return apply_profile(model, p)


def setup_mc3(model):
    """旧接口：MC3 氢营养产甲烷（= methanogen_h2 profile）。"""
    p = _load_profile("methanogen_h2")
    return apply_profile(model, p)
