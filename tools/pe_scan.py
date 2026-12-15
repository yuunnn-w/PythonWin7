#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pe_scan.py -- scan one PE file's imports against a per-OS API baseline.

Development-machine CLI.  The PE parsing itself lives in
`src/pywin7gate/pe.py` (the copy that ships inside every patched tree); this
tool only adds what a checkout has and a tree does not: the ability to read the
baseline straight from the YY-Thunks analyzer database file
(`assets/baseline/<arch>/<build>.txt`, INI-like `[dllname]` sections with
`ordinal=FunctionName` lines) instead of the JSON that `tools/make_baseline.py`
generates from it.  That is how the bundled JSON is checked against upstream.

What it reports
---------------
1. Which imports of the file are NOT resolvable on the baseline OS -- the exact
   list of "will not load on this Windows" items.
2. Optionally, with --extra-dir, imports that are resolved by privately
   deployed DLLs (our tree-root backport pack: ucrtbase.dll, api-ms-win-*.dll,
   Kx*.dll, ...).  Forwarded exports are chased recursively, because
   KB2999226's api-ms-win-core-*.dll forward into kernel32 and friends.

Usage
-----
    pe_scan.py FILE [FILE ...] [--target 6.1.7600] [--arch x64]
               [--extra-dir DIR ...] [--json OUT.json] [--quiet] [--tree]

    --tree       treat every directory containing a scanned file as an
                 --extra-dir (models "DLLs next to the binary are found").
    --config-root DIR   where <arch>/<target>.txt lives
                        (default: <repo>/assets/baseline, auto-detected).

Exit code: 0 = everything resolvable, 1 = missing imports found,
2 = usage/parse error.
"""
import argparse
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))

# A patched tree's interpreter preloads pywin7gate (its sitecustomize audit
# hook) from its own Lib\; evict those so this checkout's code is used.
for _m in [m for m in list(sys.modules)
           if m == "pywin7gate" or m.startswith("pywin7gate.")]:
    del sys.modules[_m]

from pywin7gate import pe as pemod                            # noqa: E402
from pywin7gate.pe import ExtraDllIndex, PEError, scan_file   # noqa: E402

MACHINE_NAMES = pemod.MACHINE_NAMES


# --------------------------------------------------------------------------
# OS baseline (YY-Thunks analyzer Config format)
# --------------------------------------------------------------------------

def find_config_root():
    # PythonWin7/tools/pe_scan.py: the vendored copy at PythonWin7/assets/
    # baseline is the normal answer; the other two cover a checkout that keeps
    # the database in tools/Config (the upstream layout).
    for cand in (os.path.join(HERE, "Config"),
                 os.path.join(os.path.dirname(HERE), "Config"),
                 os.path.join(os.path.dirname(HERE), "assets", "baseline"),
                 os.path.join(os.path.dirname(os.path.dirname(HERE)),
                              "..", "tools", "Config"),
                 os.path.join(os.path.dirname(os.path.dirname(
                     os.path.dirname(HERE))), "tools", "Config")):
        cand = os.path.normpath(cand)
        if os.path.isdir(cand):
            return cand
    return None


def load_baseline(config_root, arch, target):
    """Return dict dll_name(lower) -> set(function names lower)."""
    path = os.path.join(config_root, arch, target + ".txt")
    if not os.path.isfile(path):
        raise PEError("baseline not found: " + path)
    db = {}
    cur = None
    with open(path, "r", encoding="ascii", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            if line.startswith("[") and line.endswith("]"):
                cur = line[1:-1].lower()
                db.setdefault(cur, set())
            elif cur is not None and "=" in line:
                _ord, _eq, name = line.partition("=")
                name = name.strip()
                if name:
                    db[cur].add(name.lower())
    return db


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="+")
    ap.add_argument("--target", default="6.1.7600")
    ap.add_argument("--arch", default="x64")
    ap.add_argument("--config-root", default=None)
    ap.add_argument("--extra-dir", action="append", default=[])
    ap.add_argument("--tree", action="store_true")
    ap.add_argument("--json", dest="json_out", default=None)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    config_root = args.config_root or find_config_root()
    if not config_root:
        print("error: cannot locate Config database dir", file=sys.stderr)
        return 2
    try:
        baseline = load_baseline(config_root, args.arch, args.target)
    except PEError as e:
        print("error:", e, file=sys.stderr)
        return 2

    extra = ExtraDllIndex(args.extra_dir)
    results = []
    rc = 0
    for f in args.files:
        try:
            if args.tree:
                extra.add_dir(os.path.dirname(os.path.abspath(f)))
            r = scan_file(f, baseline, extra)
        except (PEError, struct.error, OSError) as e:
            r = {"file": f, "error": str(e)}
            rc = 1
        results.append(r)

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fp:
            json.dump(results, fp, indent=1, ensure_ascii=False)

    if not args.quiet:
        for r in results:
            print("=" * 70)
            print(r["file"])
            if "error" in r:
                print("  ERROR:", r["error"])
                continue
            print("  machine=%s  PE OS=%s  subsystem=%s  resolved=%d" %
                  (r["machine"], r["os_version"], r["subsystem_version"],
                   r["ok_count"]))
            if r["missing"]:
                rc = 1
                by_dll = {}
                for m in r["missing"]:
                    by_dll.setdefault(m["dll"], []).append(m)
                for dll, items in sorted(by_dll.items()):
                    kinds = sorted({i["kind"] for i in items})
                    names = sorted({i["func"] for i in items})
                    print("  MISSING %-40s (%s)" % (dll, ",".join(kinds)))
                    for n in names:
                        print("      -", n)
            else:
                print("  OK: all imports resolvable on", args.target)
    return rc


if __name__ == "__main__":
    sys.exit(main())
