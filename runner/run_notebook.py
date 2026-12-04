#!/usr/bin/env python3
"""Ephemeral sandbox runner for Python Playground notebook cells.

Reads JSON payload from stdin:
  {"cells": [{"id": "...", "code": "..."}], "stdin_text": "..."}
Executes cells sequentially in a shared namespace, capturing per-cell stdout,
stderr, last-expression value (Notebook style), and matplotlib PNG figures.
"""
from __future__ import annotations

import ast
import base64
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import time
import traceback

RESULT_MARKER = "__PY_PLAYGROUND_RESULT_JSON__:"
MAX_CELL_TEXT = 24 * 1024
MAX_IMAGES_PER_CELL = 4
MAX_IMAGE_BYTES = 512 * 1024


def _setup_workdir() -> None:
    work = Path("/work")
    work.mkdir(parents=True, exist_ok=True)
    os.chdir(work)
    # Copy lightweight data/ and projects/ into writable /work so notebooks
    # that create output CSVs or charts inside data/ or projects/ succeed cleanly.
    for sub in ("data", "projects"):
        src = Path("/opt/materials") / sub
        dst = work / sub
        if src.exists() and not dst.exists():
            shutil.copytree(src, dst)
    Path("/tmp/mpl").mkdir(parents=True, exist_ok=True)


def _setup_matplotlib() -> list[str]:
    captured: list[str] = []
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        # Prefer Japanese Gothic font so Japanese titles/labels render cleanly
        matplotlib.rcParams["font.family"] = ["IPAGothic", "DejaVu Sans"]
        matplotlib.rcParams["axes.unicode_minus"] = False

        def _capture_open_figures() -> None:
            for fignum in list(plt.get_fignums()):
                if len(captured) >= MAX_IMAGES_PER_CELL:
                    break
                fig = plt.figure(fignum)
                buf = io.BytesIO()
                try:
                    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight")
                    raw = buf.getvalue()
                    if 0 < len(raw) <= MAX_IMAGE_BYTES:
                        captured.append(base64.b64encode(raw).decode("ascii"))
                except Exception:
                    pass
                finally:
                    plt.close(fig)

        plt.show = lambda *args, **kwargs: _capture_open_figures()  # type: ignore[assignment]
        plt._pg_capture = _capture_open_figures  # type: ignore[attr-defined]
    except Exception:
        pass
    return captured


def _flush_figures(captured: list[str]) -> list[str]:
    try:
        import matplotlib.pyplot as plt
        fn = getattr(plt, "_pg_capture", None)
        if callable(fn):
            fn()
    except Exception:
        pass
    out = list(captured)
    captured.clear()
    return out


def _truncate(text: str) -> str:
    if len(text) <= MAX_CELL_TEXT:
        return text
    return text[:MAX_CELL_TEXT] + "\n... [output truncated at 24 KB]"


def _format_expr(value: object) -> str:
    if value is None:
        return ""
    try:
        text = repr(value)
    except Exception:
        text = str(value)
    return _truncate(text)


def _run_cell(code: str, ns: dict[str, object], filename: str) -> tuple[str, str, str, str]:
    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    expr_text = ""
    error_text = ""

    stripped = code.strip()
    if not stripped:
        return "", "", "", ""

    try:
        tree = ast.parse(code, filename=filename, mode="exec")
    except SyntaxError:
        error_text = _truncate(traceback.format_exc(limit=0))
        return "", "", "", error_text

    last_expr_node = None
    if tree.body and isinstance(tree.body[-1], ast.Expr):
        last_expr_node = tree.body.pop()

    with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
        try:
            if tree.body:
                exec(compile(tree, filename, "exec"), ns, ns)
            if last_expr_node is not None:
                val = eval(
                    compile(ast.Expression(last_expr_node.value), filename, "eval"),
                    ns,
                    ns,
                )
                expr_text = _format_expr(val)
        except SystemExit as exc:
            if exc.code not in (None, 0):
                error_text = f"SystemExit: {exc.code}"
        except Exception:
            tb = traceback.format_exc()
            error_text = _truncate(tb)

    return _truncate(stdout_buf.getvalue()), _truncate(stderr_buf.getvalue()), expr_text, error_text


def main() -> None:
    started = time.monotonic()
    # Read single newline-delimited JSON line so runner never blocks waiting for Docker stdin EOF
    raw_in = sys.stdin.readline()
    payload = json.loads(raw_in) if raw_in.strip() else {}
    cells = payload.get("cells", [])
    stdin_text = str(payload.get("stdin_text", ""))

    _setup_workdir()
    needs_mpl = any(
        ("matplotlib" in str(c.get("code", "")) or "plt." in str(c.get("code", "")) or ".plot(" in str(c.get("code", "")))
        for c in cells
    )
    captured_figs = _setup_matplotlib() if needs_mpl else []

    # Replace sys.stdin with provided stdin lines so input() works cleanly
    sys.stdin = io.StringIO(stdin_text)

    ns: dict[str, object] = {"__name__": "__main__"}
    results: list[dict[str, object]] = []
    overall_ok = True

    for idx, cell in enumerate(cells):
        cid = str(cell.get("id", f"cell-{idx + 1}"))
        code = str(cell.get("code", ""))
        t0 = time.monotonic()
        stdout_s, stderr_s, expr_s, err_s = _run_cell(code, ns, f"<cell {idx + 1}>")
        images = _flush_figures(captured_figs)
        cell_ms = int((time.monotonic() - t0) * 1000)

        results.append(
            {
                "id": cid,
                "stdout": stdout_s,
                "stderr": stderr_s,
                "expr": expr_s,
                "error": err_s,
                "images": images,
                "elapsed_ms": cell_ms,
            }
        )
        if err_s:
            overall_ok = False
            break

    total_ms = int((time.monotonic() - started) * 1000)
    out = {
        "status": "ok" if overall_ok else "runtime_error",
        "elapsed_ms": total_ms,
        "cells": results,
    }
    sys.__stdout__.write("\n" + RESULT_MARKER + json.dumps(out, ensure_ascii=False) + "\n")
    sys.__stdout__.flush()


if __name__ == "__main__":
    main()
