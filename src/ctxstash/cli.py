"""ctxstash command-line interface."""

import os
import sys

from . import collect as collect_mod
from . import core

VERSION = "0.1.0"

# ---- tiny color helpers (no dep) ----
_COLOR = sys.stderr.isatty() and not os.environ.get("NO_COLOR")


def _c(code, s):
    return f"\x1b[{code}m{s}\x1b[0m" if _COLOR else s


def red(s): return _c("31", s)
def green(s): return _c("32", s)
def yellow(s): return _c("33", s)
def dim(s): return _c("2", s)
def bold(s): return _c("1", s)


HELP = f"""{bold('ctxstash')} — pack a codebase into one LLM-ready Markdown file (with token count). Zero deps.

{bold('Usage')}
  ctxstash [paths...] [options]        Pack files (default path: .) to stdout
  ctxstash . > context.md              Redirect into a file
  ctxstash src -o context.md           Or write with -o

{bold('Options')}
  -o, --out <file>        Write to a file instead of stdout
  -i, --include <globs>   Only include matching files (comma-separated, e.g. "*.js,*.ts")
  -e, --exclude <globs>   Exclude matching files (comma-separated)
      --tree              Print only the file tree (no contents)
      --no-tree           Omit the file-tree overview from the packed output
      --estimate          Print only stats (files, size, ~tokens) — pack nothing
      --max-size <size>   Skip files larger than this (e.g. 256kb, 1mb; default: no limit)
      --no-default-ignore Don't auto-skip node_modules/.git/dist/lockfiles/etc.
      --no-color          Disable colored stderr
  -h, --help              Show this help
  -v, --version           Show version

{bold('Notes')}
  Binary files are skipped automatically. The summary always goes to stderr,
  so `ctxstash > context.md` stays clean. Token counts are an estimate (~4 chars/token).

{bold('Exit')}  0 ok · 1 nothing to pack · 2 error
"""


def fail(msg):
    sys.stderr.write(red(f"ctxstash: {msg}\n"))
    sys.exit(2)


def _split_list(v):
    if v is None:
        fail("option needs a value")
    return [s.strip() for s in v.split(",") if s.strip()]


def _next(argv, i):
    if i + 1 >= len(argv):
        fail(f"option {argv[i]} needs a value")
    return argv[i + 1]


def parse_args(argv):
    opts = {
        "paths": [], "include": [], "exclude": [],
        "out": None, "tree": True, "default_ignore": True, "max_size": 0, "mode": "pack",
    }
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-o", "--out"):
            opts["out"] = _next(argv, i); i += 1
        elif a in ("-i", "--include"):
            opts["include"] += _split_list(_next(argv, i)); i += 1
        elif a in ("-e", "--exclude"):
            opts["exclude"] += _split_list(_next(argv, i)); i += 1
        elif a == "--tree":
            opts["mode"] = "tree"
        elif a == "--no-tree":
            opts["tree"] = False
        elif a == "--estimate":
            opts["mode"] = "estimate"
        elif a == "--max-size":
            try:
                opts["max_size"] = core.parse_size(_next(argv, i)); i += 1
            except ValueError as e:
                fail(str(e))
        elif a == "--no-default-ignore":
            opts["default_ignore"] = False
        elif a == "--no-color":
            pass
        elif a.startswith("-"):
            fail(f"unknown option: {a} (try --help)")
        else:
            opts["paths"].append(a)
        i += 1
    if not opts["paths"]:
        opts["paths"] = ["."]
    return opts


def _summary_line(summary, skipped):
    bits = [
        f"{summary['count']} file{'' if summary['count'] == 1 else 's'}",
        core.format_bytes(summary["totalBytes"]),
        f"~{summary['totalTokens']:,} tokens",
    ]
    sk = []
    if skipped["binary"]:
        sk.append(f"{skipped['binary']} binary")
    if skipped["tooBig"]:
        sk.append(f"{skipped['tooBig']} too-big")
    if skipped["excluded"]:
        sk.append(f"{skipped['excluded']} excluded")
    line = f"{green('✓')} packed {bold(' · '.join(bits))}"
    if sk:
        line += dim(f"  (skipped {', '.join(sk)})")
    return line


def _print_estimate(files, skipped):
    s = core.summarize(files)
    sys.stdout.write(f"{bold('files')}    {s['count']}\n")
    sys.stdout.write(f"{bold('size')}     {core.format_bytes(s['totalBytes'])}\n")
    sys.stdout.write(f"{bold('~tokens')}  {s['totalTokens']:,} {dim('(estimate, ~4 chars/token)')}\n")
    top = sorted(files, key=lambda f: f["tokens"], reverse=True)[:10]
    if top:
        sys.stdout.write(f"\n{bold('largest by tokens')}\n")
        for f in top:
            sys.stdout.write(f"  {('~' + format(f['tokens'], ',')).rjust(10)}  {dim(f['path'])}\n")
    sk = []
    if skipped["binary"]:
        sk.append(f"{skipped['binary']} binary")
    if skipped["tooBig"]:
        sk.append(f"{skipped['tooBig']} too-big")
    if skipped["excluded"]:
        sk.append(f"{skipped['excluded']} excluded")
    if sk:
        sys.stdout.write(dim(f"\nskipped {', '.join(sk)}\n"))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "-h" in argv or "--help" in argv:
        sys.stdout.write(HELP)
        return 0
    if "-v" in argv or "--version" in argv:
        sys.stdout.write(VERSION + "\n")
        return 0

    opts = parse_args(argv)

    try:
        files, skipped = collect_mod.collect(
            opts["paths"], include=opts["include"], exclude=opts["exclude"],
            max_size=opts["max_size"], default_ignore=opts["default_ignore"],
        )
    except FileNotFoundError as e:
        fail(str(e))

    if not files:
        sys.stderr.write(yellow("ctxstash: no matching text files found\n"))
        return 1

    if opts["mode"] == "estimate":
        _print_estimate(files, skipped)
        return 0

    if opts["mode"] == "tree":
        output = core.build_tree([f["path"] for f in files]) + "\n"
    else:
        output = core.render_context(files, tree=opts["tree"])

    if opts["out"]:
        try:
            with open(opts["out"], "w", encoding="utf-8") as fh:
                fh.write(output)
        except OSError as e:
            fail(f"could not write {opts['out']}: {e}")
        sys.stderr.write(_summary_line(core.summarize(files), skipped) + dim(f" → {opts['out']}") + "\n")
    else:
        sys.stdout.write(output)
        sys.stderr.write(_summary_line(core.summarize(files), skipped) + "\n")
    return 0
