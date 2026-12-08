from gemflow.commands import correct as gc
from gemflow.core import workflow as w


def test_rules_are_complete():
    for key in ("R1_false_negative_substrate", "R2_false_positive_auxotrophy",
                "R3_false_product", "R4_boundary_or_medium",
                "R5_annotation_promote", "R6_annotation_demote"):
        assert key in gc.RULES
        assert gc.RULES[key]["actions"]


def test_question_schema():
    q = w._question_for("find", {"domain": "Bacteria", "bitscore": 200,
                                 "pathways": "all", "threads": 16})
    assert q["stage"] == "find"
    assert {f["key"] for f in q["fields"]} >= {"domain", "bitscore", "threads"}


def test_next_stage():
    assert w._next_stage("find") == "find-transport"
    assert w._next_stage("fill") == "analyze"
    assert w._next_stage("unknown") == "analyze"
