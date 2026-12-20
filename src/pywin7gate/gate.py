# -*- coding: utf-8 -*-
"""pywin7gate.gate -- scan / decide / fix orchestration for third-party
binaries (wheel .pyd/.dll/.exe) so they load on a bare Windows 7 SP1.

Decision table (per missing import, after resolving against the bare-Win7
baseline plus everything deployed in the tree root):

  1. DLL is part of the private pack (ucrt/api-ms/vcruntime/msvcp140/Kx*)
     -> OK.  If the importing file is an .exe in a subdirectory, the pack
     is provisioned next to it.
  2. DLL is a real system DLL but the *function* is Win8+ (e.g.
     kernel32!GetThreadDescription)
     -> redirect that import to a Kx*.dll that exports the same symbol
        (offline IAT surgery, original backed up as <file>.pyw7bak).
  3. DLL is unknown (not in baseline, not in tree) -> look for a vendored
     copy inside site-packages (delvewheel "<pkg>.libs" convention):
     copy it next to every .pyd that imports it.
  4. DLL is a known optional backend that is absent on any stock Windows
     (MPI/MATLAB/commercial solver SDKs, debug CRTs, Qt5 add-ons, ...)
     -> note it, do not fail the package.
  5. Otherwise -> REJECT: the package cannot run on bare Win7; the gate
     reports the exact blocker and (on pip-wrap) suggests uninstalling.

The same classification is used for the verification re-scan after a fix, so a
file is never rejected for a gap that this decision table can cover.

Every fix is recorded in <site-packages>/.pywin7-gate-manifest.json with
before/after SHA-256 so it can be verified or rolled back later.
"""
import datetime
import hashlib
import json
import os
import sys

from . import pe as pemod
from . import fixers

MANIFEST_NAME = ".pywin7-gate-manifest.json"

# DLL names covered by the tree-root pack (checked against real files at
# runtime; prefixes matched case-insensitively)
PACK_PREFIXES = (
    "api-ms-win-crt-",
    "api-ms-win-eventing-provider-",
    "vcruntime140",
    "msvcp140",
    "python3",      # python3.dll / python3XX.dll / python3XXt.dll 核心 DLL
)
PACK_EXACT = {
    "ucrtbase.dll", "api-ms-win-core-path-l1-1-0.dll",
    "api-ms-win-core-file-l1-2-0.dll", "api-ms-win-core-file-l2-1-0.dll",
    "api-ms-win-core-localization-l1-2-0.dll",
    "api-ms-win-core-processthreads-l1-1-1.dll",
    "api-ms-win-core-synch-l1-2-0.dll", "api-ms-win-core-timezone-l1-1-0.dll",
    "api-ms-win-core-xstate-l2-1-0.dll",
    "kxbase.dll", "kxuser.dll", "kxadvapi.dll", "kxcom.dll", "kxcrt.dll",
    "kxcryp.dll", "kxdw.dll", "kxdx.dll", "kxmi.dll", "kxnet.dll",
    "kxnt.dll", "kxschanl.dll", "kxuia.dll", "kexdll.dll",
}
# DLLs we explicitly refuse to support (see plan doc): their dependencies
# cannot be satisfied on bare Win7.
UNSUPPORTED_DLLS = {"msvcp_win.dll", "icuuc.dll", "dwrw10.dll",
                    "mfdevmgr.dll", "mshtmlmedia.dll"}

# Provider DLLs of optional third-party backends that are simply not present
# on any stock Windows box (MPI runtimes, MATLAB engine, commercial solver
# SDKs, debug CRTs, Qt5 add-on modules the PyQt5 wheel never shipped, numba's
# optional TBB pool, ...).  A wheel that imports one of them from a plugin it
# will never load is not a Win7 defect: the feature is dead there too.  Used
# by the gate decision and by tools/scan_tree.py -- one list, one judgement.
OPTIONAL_PROVIDERS = {
    "impi.dll", "msmpi.dll", "msmpires.dll",
    "libmx.dll", "libmat.dll", "libeng.dll",
    "libmad.dll", "libhsl.dll",                      # casadi's HSL MA27 plugin
    "msvcr120.dll", "msvcr120d.dll", "msvcp120.dll",
    "vcruntime140d.dll", "vcruntime140_1d.dll", "ucrtbased.dll",
    "msvcp140d.dll", "concrt140d.dll",
    "tbb12.dll", "tbbmalloc.dll", "tbbmalloc_proxy.dll",
    "libxprs.dll", "knitro.dll", "worhp.dll", "snopt7.dll", "cpoptimizer.dll",
    "conopt.dll", "conopt4.dll", "ma27.dll",
    "qt53drender.dll", "qt53dcore.dll", "qt53dextras.dll", "qt53dinput.dll",
    "qt53dlogic.dll", "qt53dquick.dll", "qt53dquickrender.dll",
    "qt53danimation.dll", "qt53dquickscene2d.dll",
    "qt5webengine.dll", "qt5webenginecore.dll", "qt5webenginewidgets.dll",
    "qt5multimediaquick.dll",
    # the two Qt5 modules that pyqt5-qt5's Qt53D*/Scene3D plugin binaries
    # import but never ships: they exist on a pip PyQt5 install on no Windows
    # version, so a Qt 3D or Gamepad plugin failing to load is not a Win7 gap.
    # (The only thing in our trees that ever carried them was the qt5-tools /
    # qt5-applications bundle, which 0.2.0 no longer ships -- see CHANGELOG.)
    "qt5concurrent.dll", "qt5gamepad.dll",
    # netCDF4's HDF5 filter plugins reference host/compression libraries the
    # upstream wheel does not ship (a delvewheel naming defect): missing them
    # only makes that filter unavailable, on any OS.
    "netcdf.dll", "hdf5.dll", "hdf5_hl.dll", "szip.dll",
    "snappy.dll", "libbz2.dll", "zlib-ng2.dll",
    # winpty's Win10+ ConPTY host (Win7 uses the pipe backend, never this)
    "icu.dll",
    # magika.exe's DirectML inference backend (Win10 1903+; the Python API
    # path uses onnxruntime CPU instead)
    "dxcore.dll", "directml.dll",
}
OPTIONAL_PROVIDER_PREFIXES = ("vtk",)


def is_optional_provider(dll_low):
    return (dll_low in OPTIONAL_PROVIDERS or
            dll_low.startswith(OPTIONAL_PROVIDER_PREFIXES))

# Files matching this pattern are build-time launcher stubs shipped inside
# packages (distlib's w32/w64/t32/t64(-arm) stubs, etc.): they contain x86
# machine code but are never loaded directly by the OS loader (distlib
# copies and rewrites them when generating Scripts entry points), so they
# are exempt from gating.
import re as _re
GATE_EXEMPT_RE = _re.compile(r"^[wt](32|64)(-arm)?\.exe$", _re.IGNORECASE)


def is_gate_exempt(path):
    return bool(GATE_EXEMPT_RE.match(os.path.basename(path)))


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tree_root():
    return os.path.normpath(sys.exec_prefix)


def site_packages():
    return os.path.join(tree_root(), "Lib", "site-packages")


def manifest_path(sp=None):
    return os.path.join(sp or site_packages(), MANIFEST_NAME)


def load_manifest(sp=None):
    try:
        with open(manifest_path(sp), "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"version": 1, "files": {}}


def save_manifest(m, sp=None):
    path = manifest_path(sp)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(m, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def file_stamp(path):
    st = os.stat(path)
    return {"size": st.st_size, "mtime": int(st.st_mtime),
            "sha256": _sha256(path)}


def is_stamped(path, manifest=None, sp=None):
    m = manifest or load_manifest(sp)
    rel = os.path.relpath(path, sp or site_packages())
    rec = m["files"].get(rel)
    if not rec or rec.get("status") not in ("fixed", "ok"):
        return False
    try:
        st = os.stat(path)
    except OSError:
        return False
    return (st.st_size == rec["stamp"]["size"] and
            int(st.st_mtime) == rec["stamp"]["mtime"])


class _ChainedExtra:
    """Resolution view over several ExtraDllIndex objects: the tree-wide pack
    plus one directory.  scan_file only ever asks an index to resolve, so
    chaining is enough, and it lets the tree-wide half be built once instead
    of once per gated file."""

    def __init__(self, chain):
        self.chain = chain

    def resolve(self, dll, func, baseline, depth=0):
        return any(ix.resolve(dll, func, baseline, depth) for ix in self.chain)

    def has_dll(self, dll):
        return any(ix.has_dll(dll) for ix in self.chain)

    def exports_of(self, dll):
        for ix in self.chain:
            exp = ix.exports_of(dll)
            if exp:
                return exp
        return {}


class GateContext:
    def __init__(self, root=None, sp=None, log=print, runtime=None):
        self.root = os.path.normpath(root) if root else tree_root()
        self.sp = os.path.normpath(sp) if sp else site_packages()
        self.log = log
        # runtime=True means the tree has the injection layer installed
        # (PyKexLdr entry points + KexDll/PyKexBoot in the root): .pyd/.dll
        # loads are then covered by PyKexBoot's in-memory import rewrite and
        # need no on-disk surgery.  None = auto-detect.
        self.runtime = runtime
        self.baseline = None
        self.extra = None
        self.kx_index = None
        self.pack_files = None
        self._dir_extra = {}      # dirname -> ExtraDllIndex (built once each)
        self._scan_extra = {}     # dirname -> chained index handed to scan_file
        self.dll_index = None     # dll name (lower) -> vendored path in site-packages

    def lazy_init(self):
        if self.baseline is not None:
            return
        self.baseline = pemod.load_baseline()
        self.extra = pemod.ExtraDllIndex([self.root,
                                          os.path.join(self.root, "DLLs")])
        self.kx_index = fixers.build_kx_index(self.root)
        self.pack_files = [
            os.path.join(self.root, f) for f in sorted(os.listdir(self.root))
            if f.lower().endswith(".dll") and (
                f.lower().startswith(PACK_PREFIXES) or
                f.lower() in PACK_EXACT)]
        if self.runtime is None:
            self.runtime = (
                os.path.isfile(os.path.join(self.root, "PyKexBoot.dll")) and
                os.path.isfile(os.path.join(self.root, "KexDll.dll")))

    def dll_exports(self, dll_low):
        """Export name set (lower) for a DLL we can redirect/retarget to:
        a Kx*.dll in the tree, a Win7-baseline system DLL, or a DLL file in
        the tree root.  None when unknown."""
        if dll_low in self.kx_index:
            return self.kx_index[dll_low]
        if dll_low in self.baseline:
            return set(self.baseline[dll_low])
        p = os.path.join(self.root, dll_low)
        if os.path.isfile(p):
            try:
                _i, exp = pemod.PEFile(p).exports()
                return {e.lower() for e in exp}
            except (pemod.PEError, OSError):
                return None
        return None

    def pack_covers(self, dll):
        low = dll.lower()
        if low in UNSUPPORTED_DLLS:
            return False
        if low in PACK_EXACT:
            return True
        return low.startswith(PACK_PREFIXES)

    def scan_index_for(self, dirname):
        """Import-resolution index for one binary: the tree-wide pack plus that
        binary's own directory.  Both halves are built once and reused, which is
        what keeps a full-tree gate linear instead of quadratic."""
        self.lazy_init()
        hit = self._scan_extra.get(dirname)
        if hit is not None:
            return hit
        ix = self._dir_extra.get(dirname)
        if ix is None:
            ix = pemod.ExtraDllIndex([dirname])
            self._dir_extra[dirname] = ix
        hit = _ChainedExtra([self.extra, ix])
        self._scan_extra[dirname] = hit
        return hit

    def forget_dir(self, dirname):
        """Drop a cached directory index after writing into that directory, so
        a vendored DLL copied here is visible to the next file gated in it."""
        self._dir_extra.pop(dirname, None)
        self._scan_extra.pop(dirname, None)

    def vendored_dll(self, dll_low, for_path=None):
        """Path of a copy of this DLL inside site-packages -- either a
        delvewheel-style ``<pkg>.libs`` bundle or another package's own
        extension module (``axscript.pyd``-style sibling imports) -- or None.
        One walk of site-packages feeds every later lookup.

        Several files can carry the same DLL name: a package's own bundle
        (``<pkg>.libs`` or ``<pkg>/lib``) plus the flattened copy this pipeline
        put next to the importer.  The bundle wins -- an old flattened copy
        otherwise shadows the real one, and a package that was upgraded in place
        fails to load (torch 2.16 with a leftover torch 2.15 copy does exactly
        that).  Ties break on shallower path, then newer file.
        """
        if self.dll_index is None:
            idx = {}
            for root, _d, files in os.walk(self.sp):
                for fn in files:
                    if fn.lower().endswith((".dll", ".pyd")):
                        idx.setdefault(fn.lower(), []).append(os.path.join(root, fn))
            self.dll_index = idx
        cands = self.dll_index.get(dll_low)
        if not cands:
            return None
        if len(cands) == 1:
            return cands[0]
        same_dir_of = os.path.dirname(os.path.abspath(for_path or ""))

        def rank(p):
            try:
                mtime = os.path.getmtime(p)
            except OSError:
                mtime = 0.0
            next_to_importer = 1 if os.path.dirname(os.path.abspath(p)) == same_dir_of else 0
            depth = len(os.path.relpath(p, self.sp).split(os.sep))
            return (next_to_importer, depth, -mtime)

        return min(cands, key=rank)


def _classify(ctx, path, missing, runtime_cover):
    """Decide every unresolvable import of one binary.

    This function IS the gate decision, and it is used both before a fix and
    for the verification re-scan: the re-scan rejects a file only when the
    same judgement still finds nothing that could cover the import, not merely
    because the import is not statically resolvable.  Returns a dict of jobs
    (redirects / retargets / vendored copies), blockers and action notes.
    """
    by_dll = {}
    for m in missing:
        by_dll.setdefault(m["dll"], []).append(m["func"])

    redirects, retargets, vendored = [], [], []
    blockers, actions = [], []
    # Machine-readable twin of `actions`: every gap that IS resolvable and the
    # mechanism that resolves it.  tools/scan_tree.py counts from this instead
    # of running its own copy of the judgement -- two tools judging the same
    # tree by different rules was a recurring bug class in 0.1.x.
    covers = []

    def block(dll, funcs, kind, note):
        """Record one unfixable gap twice: a machine-readable blocker (goes in
        the manifest, so `status` can explain a rejection instead of just
        counting it) and the human line the CLI prints."""
        fl = sorted(funcs)
        blockers.append({"dll": dll, "funcs": fl[:8], "n_funcs": len(fl),
                         "kind": kind, "runtime_coverable": False,
                         "note": note})
        actions.append("BLOCKED: %s (%s) -- %s" % (dll, ", ".join(fl[:4]), note))

    for dll, funcs in sorted(by_dll.items()):
        if ctx.pack_covers(dll):
            actions.append("pack-covered: " + dll)
            covers.append({"kind": "pack-covered", "dll": dll})
            continue
        low = dll.lower()
        if low in UNSUPPORTED_DLLS:
            block(dll, funcs, "unsupported-dll",
                  "unsupported on bare Win7 (no Win7 implementation of its "
                  "own imports)")
            continue
        if low in ctx.baseline:
            # system dll missing some functions.  Preferred: point the whole
            # descriptor at a Kx*.dll that re-exports this DLL's entire
            # surface -- one change instead of one per function, and it works
            # where the per-function trick cannot (a donor name has to be no
            # longer than the import it replaces).
            whole = fixers.find_kx_retarget(dll, funcs, ctx.kx_index,
                                            ctx.baseline)
            if whole and not runtime_cover:
                retargets.append((dll, whole))
                covers.append({"kind": "retarget-static", "dll": dll,
                               "target": whole, "funcs": sorted(funcs)})
                continue
            # otherwise: Kx redirect per function
            for fn in sorted(funcs):
                own = fixers.find_own_impl(fn)
                if own:
                    # our own implementation always wins over the Kx stub, and
                    # it is patched statically even in runtime-cover mode: the
                    # load-time rewrite is DLL-name based and would land on the
                    # Kx stub again
                    redirects.append((dll, fn, own))
                    covers.append({"kind": "redirect-static", "dll": dll,
                                   "target": own, "funcs": [fn]})
                    continue
                tgt = fixers.find_kx_target(dll, fn, ctx.kx_index)
                if tgt:
                    if runtime_cover:
                        actions.append("runtime-cover: %s!%s (%s)" %
                                       (dll, fn, tgt))
                        covers.append({"kind": "runtime-cover", "dll": dll,
                                       "target": tgt, "funcs": [fn]})
                    else:
                        redirects.append((dll, fn, tgt))
                        covers.append({"kind": "redirect-static", "dll": dll,
                                       "target": tgt, "funcs": [fn]})
                else:
                    block(dll, [fn], "no-kx-impl",
                          "no Kx implementation of %s!%s" % (dll, fn))
            continue
        # unknown dll -> covered by the runtime redirect table?  The target has
        # to provide the imported FUNCTIONS, not merely exist: an api-set name
        # can be redirected to a Kx*.dll that never implemented it (the WinRT
        # apartment-shutdown calls are the example), and that is a real gap,
        # not a cover.  Same rule in both modes, so the gate and scan_tree
        # reach the same verdict.
        rtgt = fixers.find_runtime_redirect(dll)
        if rtgt:
            exp = ctx.dll_exports(rtgt.lower())
            if exp is None:
                block(dll, funcs, "no-redirect-target",
                      "redirect target %s is not in the tree" % rtgt)
            else:
                lack = [f for f in funcs
                        if f and not f.startswith("#") and f.lower() not in exp]
                if lack:
                    block(dll, lack, "redirect-target-lacks-func",
                          "%s redirects to %s, which does not export it"
                          % (dll, rtgt))
                elif runtime_cover:
                    actions.append("runtime-cover: %s -> %s" % (dll, rtgt))
                    covers.append({"kind": "runtime-cover", "dll": dll,
                                   "target": rtgt, "funcs": sorted(funcs)})
                else:
                    retargets.append((dll, rtgt))
                    covers.append({"kind": "retarget-static", "dll": dll,
                                   "target": rtgt, "funcs": sorted(funcs)})
            continue
        # unknown dll -> vendored inside site-packages?
        hit = ctx.vendored_dll(low, path)
        if hit:
            vendored.append(hit)
            covers.append({"kind": "vendored-copy", "dll": dll,
                           "target": hit, "funcs": sorted(funcs)})
        elif is_optional_provider(low):
            actions.append("optional-absent: " + dll)
            covers.append({"kind": "optional-absent", "dll": dll})
        else:
            block(dll, funcs, "dll-not-found",
                  "DLL not found in the tree or in site-packages "
                  "(a package that resolves it with os.add_dll_directory "
                  "can still work -- verify by import)")

    return {"redirects": redirects, "retargets": retargets,
            "vendored": vendored, "blockers": blockers, "actions": actions,
            "covers": covers}


def classify_file(path, ctx, runtime_cover=None):
    """Scan one binary with this tree's own resolution model and return the
    scan record with the decision attached.

    `gate_file()` uses it before applying a fix and again to verify the result;
    `tools/scan_tree.py` uses it for the whole-tree audit.  One judgement, two
    tools -- they cannot drift apart (that drift was a recurring defect in
    0.1.x).  `runtime_cover=None` means "whatever this tree actually does":
    with the runtime layer installed, a .pyd/.dll is loaded into an
    already-injected process and PyKexBoot rewrites its imports in memory at
    load time, so Kx/redirect-coverable gaps need no on-disk change; a .exe can
    start a process of its own, whose imports are snapped before injection
    reaches it, so .exe always needs the static treatment.
    """
    ctx.lazy_init()
    extra = ctx.scan_index_for(os.path.dirname(path))
    try:
        r = pemod.scan_file(path, ctx.baseline, extra)
    except (pemod.PEError, OSError) as e:
        return {"file": path, "status": "error", "error": str(e)}
    if runtime_cover is None:
        runtime_cover = bool(ctx.runtime) and not path.lower().endswith(".exe")
    r["runtime_cover"] = runtime_cover
    # an amd64 baseline cannot judge a foreign-architecture image at all
    r["decision"] = (_classify(ctx, path, r["missing"], runtime_cover)
                     if r["missing"] and r["machine"] == "x64"
                     else _empty_decision())
    return r


def _empty_decision():
    return {"redirects": [], "retargets": [], "vendored": [], "blockers": [],
            "actions": [], "covers": []}


def gate_file(path, ctx, fix=True):
    """Gate one binary. Returns a report dict."""
    r = classify_file(path, ctx)
    if r.get("status") == "error":
        return {"file": path, "status": "error", "error": r["error"]}
    here = os.path.dirname(path)
    runtime_cover = r["runtime_cover"]
    rep = {"file": path, "status": "ok", "missing": r["missing"],
           "machine": r["machine"], "subsystem": r["subsystem_version"],
           "actions": []}
    if r["machine"] != "x64":
        # amd64-only pack: non-x64 images (e.g. 32-bit helper DLLs some
        # wheels bundle) can never load into this interpreter; do not let
        # them fail the package
        rep["note"] = "non-x64 image, not gated"
        rep["missing"] = []
        return rep
    if not r["missing"]:
        return rep

    dec = r["decision"]
    rep["actions"].extend(dec["actions"])
    redirects, retargets, vendored_needed = (dec["redirects"], dec["retargets"],
                                             dec["vendored"])
    rejected = [b["note"] for b in dec["blockers"]]

    if rejected:
        rep["status"] = "rejected"
        rep["rejected"] = ["%s (%s) -- %s" % (b["dll"], ", ".join(b["funcs"]),
                                              b["note"])
                          for b in dec["blockers"]]
        rep["blockers"] = dec["blockers"]
        return rep

    if not fix:
        if redirects or retargets or vendored_needed:
            rep["status"] = "fixable"
            rep["redirects"] = ["%s!%s -> %s" % j[:3] for j in redirects]
            rep["retargets"] = ["%s -> %s" % j[:2] for j in retargets]
            rep["vendored"] = vendored_needed
        return rep

    try:
        if redirects or retargets:
            from .iatpatch import IATPatcher
            p = IATPatcher(path)
            for src, fn, tgt in redirects:
                p.redirect(src, fn, tgt)
            for src, dst in retargets:
                p.retarget_dll(src, dst, ctx.dll_exports(dst.lower()))
            rec = p.commit(backup=True)
            n = len(rec["redirects"]) + len(rec.get("retargets", []))
            rep["actions"].append("iat-surgery: %d import(s)" % n)
            rep["redirects"] = rec["redirects"]
            if rec.get("retargets"):
                rep["retargets"] = rec["retargets"]
            if rec.get("backup"):
                rep.setdefault("artifacts", []).append(rec["backup"])
        import shutil as _shutil
        for vend in vendored_needed:
            dst = os.path.join(os.path.dirname(path),
                               os.path.basename(vend))
            if not os.path.exists(dst):
                _shutil.copy2(vend, dst)
                rep.setdefault("artifacts", []).append(dst)
            rep["actions"].append("vendored-copy: %s" %
                                  os.path.basename(vend))
        # verify: re-scan and judge the result with the same rules as above,
        # with fresh views because the copy/surgery changed this directory
        ctx.forget_dir(here)
        r2 = classify_file(path, ctx, runtime_cover=runtime_cover)
        dec2 = r2["decision"]
        left = dec2["blockers"] + [
            {"dll": src, "funcs": [fn], "n_funcs": 1, "kind": "not-applied",
             "runtime_coverable": False,
             "note": "job left over after applying fixes"}
            for src, fn, _t in dec2["redirects"]] + [
            {"dll": src, "funcs": [], "n_funcs": 0, "kind": "not-applied",
             "runtime_coverable": False,
             "note": "job left over after applying fixes"}
            for src, _d in dec2["retargets"]]
        if left:
            rep["status"] = "rejected"
            rep["rejected"] = ["still blocked after fix: %s (%s)" %
                               (b["dll"], ", ".join(b["funcs"]) or "-")
                               for b in left]
            rep["blockers"] = left
        elif rep["actions"]:
            rep["status"] = "fixed"
    except Exception as e:  # noqa: BLE001 -- gate must never crash python
        rep["status"] = "error"
        rep["error"] = "fix failed: %r" % (e,)
    return rep


def iter_binaries(paths):
    for p in paths:
        if os.path.isfile(p):
            if p.lower().endswith((".pyd", ".dll", ".exe")) and \
                    not is_gate_exempt(p):
                yield p
            continue
        for root, _d, files in os.walk(p):
            for fn in files:
                fp = os.path.join(root, fn)
                if fn.lower().endswith((".pyd", ".dll", ".exe")) and \
                        not is_gate_exempt(fp):
                    yield fp


def gate_paths(paths, fix=True, ctx=None, log=print):
    ctx = ctx or GateContext(log=log)
    m = load_manifest(ctx.sp)
    changed = False
    done = 0
    report = {"fixed": [], "ok": [], "rejected": [], "error": []}
    for path in iter_binaries(paths):
        rel = os.path.relpath(path, ctx.sp)
        if is_stamped(path, m, ctx.sp):
            continue
        rep = gate_file(path, ctx, fix=fix)
        status = rep["status"]
        report.setdefault(status, []).append(rel)
        # .exe tools additionally get the runtime pack next to them
        if (fix and status in ("ok", "fixed") and
                path.lower().endswith(".exe")):
            try:
                fixers.provision_exe_dir(os.path.dirname(path),
                                         ctx.pack_files, log=log)
            except OSError:
                pass
        if fix:
            try:
                m["files"][rel] = {
                    "status": status,
                    "when": datetime.datetime.now().isoformat(
                        timespec="seconds"),
                    "stamp": file_stamp(path),
                    "actions": rep.get("actions", []),
                    "artifacts": rep.get("artifacts", []),
                    "rejected": rep.get("rejected", []),
                    "blockers": rep.get("blockers", []),
                }
                changed = True
            except OSError:
                pass
        if status == "rejected":
            log("REJECTED: %s" % rel)
            for line in rep.get("rejected", []):
                log("    %s" % line)
        elif status == "fixed":
            log("FIXED:    %s (%s)" % (rel, "; ".join(rep["actions"])))
        elif status == "error":
            log("ERROR:    %s (%s)" % (rel, rep.get("error", "?")))
        done += 1
        if done % 400 == 0:
            log("   gate progress: %d files (fixed=%d rejected=%d error=%d)" %
                (done, len(report["fixed"]), len(report["rejected"]),
                 len(report["error"])))
            if fix and changed:
                save_manifest(m, ctx.sp)   # checkpoint: a stopped run keeps
                changed = False            # its work
    if fix and changed:
        save_manifest(m, ctx.sp)
    return report
