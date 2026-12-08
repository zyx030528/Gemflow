"""Tests for the MCP security roots, error envelope and CLI echo."""
import shlex

import pytest

from gemflow.commands.mcp_envelope import (
    GFlowError, Roots, cli_all, cli_build, cli_revise, cli_run, echo,
    envelope,
)


def test_envelope_success():
    @envelope
    def ok_fn():
        return {"a": 1}

    out = ok_fn()
    assert out == {"ok": True, "data": {"a": 1}}


def test_envelope_gflow_error():
    @envelope
    def bad():
        raise GFlowError("PATH_OUTSIDE_ROOTS", "outside", "security.path")

    out = bad()
    assert out["ok"] is False
    assert out["code"] == "PATH_OUTSIDE_ROOTS"
    assert out["error_key"] == "security.path"


def test_envelope_internal_error():
    @envelope
    def boom():
        raise ValueError("x")

    out = boom()
    assert out["ok"] is False
    assert out["code"] == "INTERNAL_ERROR"


def test_roots_accept_and_reject(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "in.csv").write_text("x", encoding="utf-8")
    roots = Roots(runs_root=tmp_path / "runs", data_root=data, read_roots=[],
                  content_max_bytes=1024)

    assert roots.check_input(str(data / "in.csv")).exists()

    with pytest.raises(GFlowError) as e1:
        roots.check_input(str(data / ".." / "in.csv"))
    assert e1.value.code == "PATH_REJECTED"

    outside = tmp_path / "other"
    outside.mkdir()
    (outside / "f.txt").write_text("x", encoding="utf-8")
    with pytest.raises(GFlowError) as e2:
        roots.check_input(str(outside / "f.txt"))
    assert e2.value.code == "PATH_OUTSIDE_ROOTS"

    with pytest.raises(GFlowError) as e3:
        roots.check_input(str(data / "missing.txt"))
    assert e3.value.code == "PATH_NOT_FOUND"


def test_roots_size_cap(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    big = data / "big.tsv"
    big.write_text("a" * 100, encoding="utf-8")
    roots = Roots(runs_root=tmp_path / "runs", data_root=data, read_roots=[],
                  content_max_bytes=10)
    with pytest.raises(GFlowError) as e:
        roots.check_input(str(big))
    assert e.value.code == "PATH_TOO_LARGE"


def test_echo_attaches_cli_command():
    out = echo({"a": 1}, "gemflow build x --memote", {"memote": True})
    assert out["cli_command"] == "gemflow build x --memote"
    assert out["config_json"] == {"memote": True}
    assert out["reproducible"] is True


def test_cli_run_reconstructs_flags():
    cmd = cli_run("/d/g.fna", "Bacteria", "heterotroph_glucose", 8, 150, "",
                  "myb", True, True, "draft")
    toks = shlex.split(cmd)
    assert toks[:2] == ["gemflow", "run"]
    assert "-d" in toks and "Bacteria" in toks
    assert "-e" in toks and "-i" in toks
    assert "--stop" in toks and "draft" in toks
    assert "--run-id" in toks and "myb" in toks
    # defaults are omitted so the command stays minimal
    cmd2 = cli_run("/d/g.fna", "Bacteria", "", 0, 200, "auto", "",
                   False, False, "find")
    assert "-b" not in shlex.split(cmd2)
    assert "--medium" not in shlex.split(cmd2)


def test_cli_revise_and_build_echo():
    assert "gemflow revise r1 --rxns a,b --apply 1" == \
        cli_revise("r1", ["a", "b"], "", 1, 1e-10, 30.0, 75.0, 70.0, 200.0)
    assert "gemflow build r1 --memote" == \
        cli_build("r1", "", True, True)
    assert "--no-analyze" in shlex.split(cli_build("r1", "", False, False))
    assert "--community" in shlex.split(
        cli_all("/d/g.fna", "Bacteria", "", 0, 200, "auto", "", True, False,
                True, True, "/d/c.yaml"))


def test_echo_roundtrip_with_cli_parser():
    """The echoed cli_command must reparse to the exact same arguments
    (MCP -> CLI equivalence)."""
    import gemflow_cli

    tokens = shlex.split(cli_run("/d/g.fna", "Bacteria", "heterotroph_glucose",
                                 8, 150, "", "myb", True, False, "draft"))
    a = gemflow_cli.build_parser().parse_args(tokens[1:])
    assert a.genome == "/d/g.fna"
    assert a.domain_hint == "Bacteria"
    assert a.profile == "heterotroph_glucose"
    assert a.threads == 8
    assert a.bitscore == 150
    assert a.eggnog is True
    assert a.stop == "draft"
    assert a.run_id == "myb"

    tokens2 = shlex.split(cli_revise("r1", ["a", "b"], "", 1,
                                     1e-10, 30.0, 75.0, 70.0, 200.0))
    a2 = gemflow_cli.build_parser().parse_args(tokens2[1:])
    assert a2.run_id == "r1"
    assert a2.rxns == "a,b"
    assert a2.apply == 1
