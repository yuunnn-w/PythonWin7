#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scan_tree.py -- whole-tree static Win7 acceptance scan.

Walks a Python tree (or any directory) and checks every .exe/.dll/.pyd against
the bare-Win7 SP1 (6.1.7600) API baseline.  The judgement is the install gate's
own (`pywin7gate.gate.classify_file`): same resolution model, same rules, so
the audit and the gate cannot disagree about a file.  The tree root and
``DLLs/`` count as privately-deployed DLL dirs (this models how the Windows
loader actually resolves siblings), and a binary's own directory is always in
its search set.

An import that does not resolve statically is put in one of these buckets
(the gate's own decision kinds):

  * runtime-covered        -- PyKexBoot's load-time import rewrite substitutes
    the descriptor in memory (KxBase.dll + PyKexBoot.dll present in the tree
    root); verified against the tree's real Kx*.dll export tables, per function.
  * static-jobs            -- resolvable, but only by changing the file: a
    whole-descriptor retarget to a Kx*.dll, a per-function IAT redirect, or a
    vendored copy.  With the runtime layer installed this is what .exe images
    get at pack time; ``--static-only`` reports it for everything, which is the
    honest measure of what the static layer alone would have to do.
  * vendored-in-tree       -- the provider DLL ships elsewhere in the tree and
    is reached through the package's own ctypes/add_dll_directory bootstrap
    (the shapely.libs case), invisible to the OS loader's static view.
  * optional-absent        -- the provider is an optional vendor runtime (MPI,
    MATLAB engine, solver SDKs, debug CRT, Qt5 add-ons the PyQt5 wheel never
    shipped, ...): the feature is dead on stock Windows too, so it is not a
    Win7 defect.
  * pack-covered           -- covered by a file the pack itself deploys
    (api-ms-win-crt-*, vcruntime/msvcp, Kx*, tree-root DLLs).

Only imports that land in none of these count as failures.

Additionally reports (as warnings, not failures) images whose PE header
declares OS/subsystem version > 6.1: they would trip the CreateProcessInternalW
subsystem-version check on Win7 -- acceptable when KxBase.dll is deployed
(it patches that check), fatal otherwise.

Usage:
    python scan_tree.py TREE [--json OUT.json] [--quiet]
                        [--max-report N] [--no-version-warn] [--static-only]
    (TREE may also be set via the PYW7_TREE environment variable)

Exit code: 0 = clean, 1 = unresolvable imports found, 2 = usage error.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))

# A patched tree's interpreter preloads pywin7gate (sitecustomize audit
# hook) from its own Lib\; evict it so this checkout's code is used.
for _m in [m for m in list(sys.modules)
           if m == "pywin7gate" or m.startswith("pywin7gate.")]:
    del sys.modules[_m]

from pywin7gate import gate as gate_mod                       # noqa: E402

BIN_EXT = (".exe", ".dll", ".pyd")
# decision kind -> report bucket
RUNTIME_KINDS = ("runtime-cover",)
JOB_KINDS = ("retarget-static", "redirect-static")
VENDORED_KINDS = ("vendored-copy",)


def iter_binaries(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for fn in sorted(filenames):
            if fn.lower().endswith(BIN_EXT):
                yield os.path.join(dirpath, fn)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("tree", nargs="?",
                    default=os.environ.get("PYW7_TREE"),
                    help="Python tree (or any directory) to scan; may also "
                         "be set via the PYW7_TREE environment variable")
    ap.add_argument("--json", dest="json_out", default=None)
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--max-report", type=int, default=200)
    ap.add_argument("--no-version-warn", action="store_true")
    ap.add_argument("--static-only", action="store_true",
                    help="do not model the runtime layer (PyKexBoot import "
                         "rewrite); everything coverable only by rewriting the "
                         "file is reported as a static job")
    args = ap.parse_args(argv)

    if not args.tree:
        print("error: no tree given; pass TREE or set PYW7_TREE",
              file=sys.stderr)
        return 2
    tree = os.path.normpath(args.tree)
    if not os.path.isdir(tree):
        print("error: not a directory: " + tree, file=sys.stderr)
        return 2

    ctx = gate_mod.GateContext(root=tree,
                               sp=os.path.join(tree, "Lib", "site-packages"),
                               runtime=False if args.static_only else None,
                               log=lambda *a, **k: None)
    ctx.lazy_init()
    runtime_mode = bool(ctx.runtime)

    scanned = 0
    skipped_non_x64 = []
    errors = []
    failures = []                      # files with at least one blocker
    version_warnings = []
    counts = {"runtime-covered": 0, "static-jobs": 0, "pack-covered": 0}
    optional_absent = []
    vendored_in_tree = []
    for path in iter_binaries(tree):
        r = gate_mod.classify_file(path, ctx)
        if r.get("status") == "error":
            errors.append({"file": path, "error": r["error"]})
            continue
        if r["machine"] != "x64":
            # this pack is amd64-only; x86/arm images (e.g. pip's vendored
            # distlib stub templates) can never be judged by the x64
            # baseline and are never executed by the deployment
            skipped_non_x64.append({"file": path, "machine": r["machine"]})
            continue
        scanned += 1
        dec = r["decision"]
        for c in dec["covers"]:
            kind = c["kind"]
            if kind in RUNTIME_KINDS:
                counts["runtime-covered"] += 1
            elif kind in JOB_KINDS:
                counts["static-jobs"] += 1
            elif kind in VENDORED_KINDS:
                vendored_in_tree.append({"file": path, **c})
            elif kind == "optional-absent":
                optional_absent.append({"file": path, **c})
            elif kind == "pack-covered":
                counts["pack-covered"] += 1
        if dec["blockers"]:
            failures.append({"file": path, "blockers": dec["blockers"]})
        # PE-version check matters only for EXE images (CreateProcess' CPIW
        # subsystem-version check); DLLs are not version-checked on load
        if not args.no_version_warn and path.lower().endswith(".exe"):
            mj, mn = (int(x) for x in r["os_version"].split("."))
            smj, smn = (int(x) for x in r["subsystem_version"].split("."))
            if (mj, mn) > (6, 1) or (smj, smn) > (6, 1):
                version_warnings.append(
                    {"file": path, "os_version": r["os_version"],
                     "subsystem_version": r["subsystem_version"]})

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump({"tree": tree, "scanned": scanned,
                       "runtime_layer": runtime_mode,
                       "files_with_blockers": failures,
                       "runtime_covered_imports": counts["runtime-covered"],
                       "static_jobs": counts["static-jobs"],
                       "pack_covered_imports": counts["pack-covered"],
                       "optional_absent_imports": optional_absent,
                       "vendored_in_tree_imports": vendored_in_tree,
                       "version_warnings": version_warnings,
                       "skipped_non_x64": skipped_non_x64,
                       "errors": errors}, f, indent=1, ensure_ascii=False)

    if not args.quiet:
        print("tree:    ", tree)
        print("scanned: ", scanned, "binaries",
              "(runtime layer modelled)" if runtime_mode
              else "(static-only model)")
        if failures:
            print("\nUNRESOLVABLE ON BARE WIN7 SP1:")
            for fr in failures[:args.max_report]:
                rel = os.path.relpath(fr["file"], tree)
                for b in fr["blockers"]:
                    print("  %s: %s!%s  [%s] %s" %
                          (rel, b["dll"], "/".join(b["funcs"][:6]),
                           b["kind"], b["note"]))
            if len(failures) > args.max_report:
                print("  ... and %d more files" %
                      (len(failures) - args.max_report))
        if version_warnings:
            print("\nPE version warnings (>6.1; need KxBase CPIW bypass):")
            for w in version_warnings[:args.max_report]:
                print("  %s (os=%s subsystem=%s)" %
                      (os.path.relpath(w["file"], tree),
                       w["os_version"], w["subsystem_version"]))
        if errors:
            print("\nunparseable files:")
            for e in errors[:args.max_report]:
                print("  %s: %s" % (os.path.relpath(e["file"], tree),
                                    e["error"]))
        if skipped_non_x64:
            print("\nskipped non-x64 images (pack is amd64-only): %d" %
                  len(skipped_non_x64))
            for s in skipped_non_x64[:10]:
                print("  %s (%s)" % (os.path.relpath(s["file"], tree),
                                     s["machine"]))
        if counts["runtime-covered"]:
            print("\nruntime-covered imports (PyKexBoot rewrites them at "
                  "load): %d" % counts["runtime-covered"])
        if counts["static-jobs"]:
            print("\nstatic jobs the gate would apply to a file (retarget / "
                  "IAT redirect): %d" % counts["static-jobs"])
        if counts["pack-covered"]:
            print("covered by a file the pack deploys: %d"
                  % counts["pack-covered"])
        for label, items in (("optional providers absent (feature equally "
                             "dead on stock Windows; not a Win7 defect)",
                             optional_absent),
                            ("provider ships elsewhere in this tree (package "
                             "bootstrap: ctypes / os.add_dll_directory)",
                             vendored_in_tree)):
            if not items:
                continue
            print("\n%s: %d" % (label, len(items)))
            by = {}
            for o in items:
                by.setdefault(o["dll"].lower(), set()).add(o["file"])
            for dll, fs in sorted(by.items()):
                print("  %s  <- %d file(s), e.g. %s" %
                      (dll, len(fs),
                       os.path.relpath(sorted(fs)[0], tree)))
    print("summary: scanned=%d missing=%d runtime-covered=%d static-jobs=%d "
          "pack-covered=%d optional-absent=%d vendored=%d version-warn=%d "
          "skipped-non-x64=%d errors=%d" %
          (scanned, len(failures), counts["runtime-covered"],
           counts["static-jobs"], counts["pack-covered"], len(optional_absent),
           len(vendored_in_tree), len(version_warnings), len(skipped_non_x64),
           len(errors)))
    return 1 if failures or errors else 0


if __name__ == "__main__":
    sys.exit(main())
