#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Console entry point for the gemflow MCP server.

Parses the full Phase-0 CLI surface first, applies it to the environment,
then imports and runs the server (so gemflow_workflow.RUNS etc. honour
--runs-root/--data-root).
"""
from __future__ import annotations

import argparse
import json
import os
import sys

VERSION = "0.2.0"


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="gemflow-mcp",
        description="gemflow MCP server (thin adapter over the official "
                    "gapseq/eggNOG/InterPro CLIs and the gemflow CLI).")
    p.add_argument("--transport", choices=["stdio", "sse", "http"],
                   default=os.environ.get("GEMFLOW_MCP_TRANSPORT", "stdio"))
    p.add_argument("--host", default=os.environ.get("GEMFLOW_MCP_HOST", "127.0.0.1"))
    p.add_argument("--port", type=int,
                   default=int(os.environ.get("GEMFLOW_MCP_PORT", "8766")))
    p.add_argument("--runs-root", default="",
                   help="writable runs root (default: $GEMFLOW_RUNS or "
                        "~/gemflow-runs)")
    p.add_argument("--data-root", default="",
                   help="read-only data root (default: $GEMFLOW_DATA or "
                        "~/gemflow-data)")
    p.add_argument("--allow-read-root", action="append", default=[],
                   help="additional read-only root; repeatable")
    p.add_argument("--content-max-bytes", type=int, default=0)
    p.add_argument("--keep-runs", type=int, default=0,
                   help="accepted for compatibility; run retention is "
                        "managed by gemflow itself")
    p.add_argument("--allow-remote-bind", action="store_true",
                   help="permit binding to a non-loopback host "
                        "(no auth/TLS; use a VPN/reverse proxy)")
    p.add_argument("-v", "--verbose", action="count", default=0)
    p.add_argument("-q", "--quiet", action="store_true")
    p.add_argument("--log-file", default="")
    p.add_argument("--self-test", action="store_true",
                   help="run the offline self-test and exit (0/1)")
    p.add_argument("--version", action="store_true")
    return p


def _configure_logging(args) -> None:
    level = "ERROR" if args.quiet else ("DEBUG" if args.verbose >= 2
                                        else "INFO" if args.verbose else "WARNING")
    import logging
    handlers: list = [logging.StreamHandler(sys.stderr)]
    if args.log_file:
        handlers.append(logging.FileHandler(args.log_file))
    logging.basicConfig(level=getattr(logging, level), handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def _apply_env(args) -> None:
    if args.runs_root:
        os.environ["GEMFLOW_RUNS"] = args.runs_root
    if args.data_root:
        os.environ["GEMFLOW_DATA"] = args.data_root
    if args.allow_read_root:
        os.environ["GEMFLOW_MCP_READ_ROOTS"] = ";".join(args.allow_read_root)
    if args.content_max_bytes:
        os.environ["GEMFLOW_MCP_CONTENT_MAX_BYTES"] = str(args.content_max_bytes)


def _self_test() -> int:
    from gemflow.commands.mcp_server import self_test
    result = self_test()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    if args.version:
        print(f"gemflow-mcp {VERSION}")
        return 0
    if args.host not in ("127.0.0.1", "localhost", "::1") and \
            args.transport in ("sse", "http") and not args.allow_remote_bind:
        print("refusing to bind a non-loopback host without "
              "--allow-remote-bind (no auth/TLS built in)", file=sys.stderr)
        return 2
    _apply_env(args)
    if args.self_test:
        return _self_test()
    _configure_logging(args)

    from gemflow.commands.mcp_server import main_run
    transport = {"stdio": "stdio", "sse": "sse", "http": "streamable-http"}[args.transport]
    main_run(transport=transport, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
