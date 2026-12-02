#!/usr/bin/env python3
"""
count_py.py

Scan all .py files in a directory tree and report:
  - total lines, code lines, comment lines, blank lines
  - character count
  - estimated token count

Usage:
  python count_py.py [ROOT] [--exclude DIR ...]
"""

import argparse
import io
import os
import sys
import tokenize
from pathlib import Path

# --- token counter (use tiktoken if available, else heuristic) --------------
try:
    import tiktoken
    _ENC = tiktoken.get_encoding("cl100k_base")

    def count_tokens(text: str) -> int:
        return len(_ENC.encode(text))

    TOKEN_METHOD = "tiktoken (cl100k_base)"
except Exception:
    _ENC = None

    def count_tokens(text: str) -> int:
        # Rough estimate: ~4 characters per token for English + code
        return max(1, len(text) // 4) if text else 0

    TOKEN_METHOD = "heuristic (len/4) — install `tiktoken` for accuracy"


SKIP_DIRS = {
    "__pycache__", ".git", ".hg", ".svn", ".venv", "venv", "env",
    ".tox", "node_modules", "build", "dist", ".mypy_cache", ".pytest_cache",
}


# --- per-file analysis ------------------------------------------------------
def analyze_file(path: Path) -> dict:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("utf-8", errors="replace")

    lines = text.splitlines()
    total_lines = len(lines)

    code_lines: set[int] = set()
    comment_lines: set[int] = set()

    try:
        for tok in tokenize.tokenize(io.BytesIO(raw).readline):
            t = tok.type
            if t == tokenize.COMMENT:
                comment_lines.add(tok.start[0])
            elif t in (
                tokenize.NL, tokenize.NEWLINE,
                tokenize.INDENT, tokenize.DEDENT,
                tokenize.ENCODING, tokenize.ENDMARKER,
            ):
                continue
            else:
                # mark every physical line this token spans
                for ln in range(tok.start[0], tok.end[0] + 1):
                    code_lines.add(ln)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        # fallback: naive line-based classification
        for i, line in enumerate(lines, 1):
            s = line.strip()
            if not s:
                continue
            (comment_lines if s.startswith("#") else code_lines).add(i)

    comment_only = comment_lines - code_lines
    blank = total_lines - len(code_lines | comment_lines)

    return {
        "total": total_lines,
        "code": len(code_lines),
        "comment": len(comment_only),
        "blank": blank,
        "chars": len(text),
        "tokens": count_tokens(text),
    }


# --- find files -------------------------------------------------------------
def find_py_files(root: Path, extra_excludes: set[str]) -> list[Path]:
    excludes = SKIP_DIRS | extra_excludes
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in excludes)
        for fn in filenames:
            if fn.endswith(".py"):
                found.append(Path(dirpath) / fn)
    found.sort()
    return found


# --- pretty printing --------------------------------------------------------
def fmt_row(cols, widths):
    return "  ".join(str(c).rjust(w) if i else str(c).ljust(w)
                     for i, (c, w) in enumerate(zip(cols, widths)))


def print_table(rows, root: Path):
    headers = ("File", "Lines", "Code", "Comment", "Blank", "Chars", "Tokens")

    # shorten paths so the table stays readable
    def rel(p: Path) -> str:
        try:
            return str(p.relative_to(root))
        except ValueError:
            return str(p)

    data = [(rel(r["path"]), r["total"], r["code"], r["comment"],
             r["blank"], r["chars"], r["tokens"]) for r in rows]

    totals = ("TOTAL",) + tuple(
        sum(row[i] for row in data) for i in range(1, len(headers))
    )
    data_with_total = data + [totals]

    widths = [len(h) for h in headers]
    for row in data_with_total:
        for i, val in enumerate(row):
            widths[i] = max(widths[i], len(str(val)))

    # cap the file column width so wide trees don't blow up the terminal
    max_file = max(20, min(widths[0], 60))
    widths[0] = max_file

    def truncate(s):
        s = str(s)
        return s if len(s) <= max_file else "..." + s[-(max_file - 3):]

    sep = "-" * (sum(widths) + 2 * (len(widths) - 1))

    print(fmt_row(headers, widths))
    print(sep)
    for row in data:
        print(fmt_row((truncate(row[0]),) + row[1:], widths))
    print(sep)
    print(fmt_row((totals[0],) + totals[1:], widths))


# --- main -------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description="Count lines/chars/tokens in Python files.")
    ap.add_argument("root", nargs="?", default=".", help="root directory (default: .)")
    ap.add_argument("--exclude", action="append", default=[],
                    metavar="DIR", help="extra directory name to skip (repeatable)")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"error: {root} is not a directory", file=sys.stderr)
        return 1

    files = find_py_files(root, set(args.exclude))
    if not files:
        print(f"No .py files found under {root}")
        return 0

    results = []
    for f in files:
        try:
            r = analyze_file(f)
            r["path"] = f
            results.append(r)
        except OSError as e:
            print(f"warning: {f}: {e}", file=sys.stderr)

    print_table(results, root)
    print()
    print(f"Scanned {len(results)} file(s) under {root}")
    print(f"Token estimate method: {TOKEN_METHOD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
