"""Tests for the MCP security roots and structured error envelope."""
import pytest

from gemflow_mcp_envelope import GFlowError, Roots, envelope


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
