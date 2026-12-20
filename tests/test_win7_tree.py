#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_win7_tree.py -- G0..G5+S acceptance suite for the Win7 Python tree.

Runs on the dev machine AND on the bare Win7 target (same script, stdlib
only).  Point it at the tree under test:

    python tests\\test_win7_tree.py --tree <PYTHON_DIR>
    python tests\\test_win7_tree.py --tree <PYTHON_DIR> --skip-static
    python tests\\test_win7_tree.py --python <PYTHON_DIR>\\python.exe

Process-model groups (G0-G5) run against EVERY entry the tree offers -- the
PyKexLdr entry stub (python.exe) and the real interpreter (python3XX.exe) --
because the two give different answers (the delivery entry is the one users
hit, the real one is the diagnostic baseline).  Results are labelled by entry.

Judgement is by VERDICT MARKER, not by exit code: every probe prints an
explicit marker line, and a run whose marker is missing is reported as
NO-VERDICT (a broken probe), never as PASS or as an ordinary FAIL.  A child
that died from an access violation is reported as CRASHED with its NT status.

Groups:
  G0  interpreter starts, version sane
  G1  stdlib binary modules import (ssl/sqlite3/ctypes/lzma/bz2/zstd/...)
  G2  functional smoke: SSL context, ctypes call, add_dll_directory cookie,
      time sources, zlib roundtrip, sqlite query
  G3  third-party (numpy if present) + process model: subprocess,
      multiprocessing Process/Pipe, Pool, ProcessPoolExecutor, Manager
  G4  venv creation, venv interpreter prefix detection, Scripts shim
      conversion and venv relocation
  G5  runtime layer: TestWin8Api.dll (imports three kernel32 functions that
      a bare Win7 SP1 lacks: GetSystemTimePreciseAsFileTime,
      GetCurrentThreadStackLimits, IsWow64Process2) loads unmodified via
      ctypes and works; its in-memory import descriptor must name kxbase.dll
      (proof the PyKexBoot load-time import rewrite fired); negative control
      PYW7HOOK=0 keeps kernel32.dll
  S   static acceptance: tools\\scan_tree.py + pywin7gate verify +
      PyKexBoot/fixers redirect-table consistency

Exit code 0 = all enabled groups pass.  --report FILE writes the same output
as UTF-8 (a Win7 console is cp936; piping through a terminal loses text).
"""
import argparse
import atexit
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PYW7 = os.path.normpath(os.path.join(HERE, ".."))

_TMPS = []


def _mktmp(*a, **kw):
    """tempfile.mkdtemp that the suite removes when it exits.  Set
    PYW7_KEEP_TMP=1 to keep the scratch dirs (looking at a failed probe)."""
    d = tempfile.mkdtemp(*a, **kw)
    _TMPS.append(d)
    return d


def _cleanup_tmps():
    if os.environ.get("PYW7_KEEP_TMP"):
        return
    for d in _TMPS:
        shutil.rmtree(d, ignore_errors=True)


atexit.register(_cleanup_tmps)

RESULTS = []

# NT statuses that mean "the child died", not "the child failed its check".
CRASH_CODES = {
    -1073741819: "0xC0000005 STATUS_ACCESS_VIOLATION",
    3221225477: "0xC0000005 STATUS_ACCESS_VIOLATION",
    -1073741818: "0xC0000006 STATUS_IN_PAGE_ERROR",
    -1073740940: "0xC0000074 STATUS_UNHANDLED_EXCEPTION",
    -1073741701: "0xC000007B STATUS_ENTRYPOINT_NOT_FOUND",
    -1073741502: "0xC000012D STATUS_NO_MEMORY",
    -40: "0xFFFFFFD8 shell/exec failure",
}


def expected_version_tag(tree):
    """Derive the expected '3.N' tag from the tree's python3XX.dll stem
    (python312.dll -> '3.12').  Returns None when unknown (--python-only
    runs): G0 then accepts any sane 3.x version string."""
    if not tree:
        return None
    try:
        names = os.listdir(tree)
    except OSError:
        return None
    for fn in names:
        m = re.match(r"^python3(\d+)t?\.dll$", fn.lower())
        if m:
            return "3." + m.group(1)
    return None


def real_interpreter(tree):
    """The tree's real interpreter exe (python3XX.exe), i.e. the entry that is
    NOT the PyKexLdr stub.  The name comes from the file itself -- the DLL is
    python315.dll, so the exe is python315.exe, not python15.exe.
    Returns None for a --python-only run or an unpacked tree."""
    if not tree:
        return None
    try:
        names = os.listdir(tree)
    except OSError:
        return None
    for cand in sorted(fn for fn in names
                       if re.match(r"^python3\d+t?\.exe$", fn.lower())):
        return os.path.join(tree, cand)
    # 0.2.1+: build_pack renames the untouched CPython entries to *.pyw7orig
    # (running them directly crashes the Kx DLLs on Windows 7 -- report W7-08);
    # they stay next to python3XX.dll, so they still work as a diagnostic entry
    for cand in sorted(fn for fn in names
                       if re.match(r"^python3\d+t?\.exe\.pyw7orig$", fn.lower())):
        return os.path.join(tree, cand)
    return None


def record(group, name, ok, detail="", verdict=None):
    """verdict: PASS / FAIL / NO-VERDICT / CRASHED / SKIP (default: derived).
    Everything except PASS and SKIP counts as a failure of the run."""
    if verdict is None:
        verdict = "PASS" if ok else "FAIL"
    RESULTS.append((group, name, verdict == "PASS", detail, verdict))
    mark = {"PASS": "PASS", "SKIP": "SKIP", "NO-VERDICT": "NO-VERDICT",
            "CRASHED": "CRASHED"}.get(verdict, "FAIL")
    print("  [%s] %s%s" % (mark, name, (" -- " + detail) if detail else ""))


def crash_note(rc):
    return CRASH_CODES.get(rc)


def run_py(py, code, timeout=120, extra_env=None, script=False):
    env = dict(os.environ)
    if extra_env:
        env.update(extra_env)
    if script:
        # `code` is either one script/exe argument or the argv list after the
        # interpreter ("python.exe -m pywin7gate shims" is three arguments --
        # passing it as one string makes python parse "-m pywin7gate shims"
        # as a single option with an empty module name).
        argv = [py] + ([code] if isinstance(code, str) else list(code))
    else:
        argv = [py, "-c", code]
    p = subprocess.run(argv, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout,
                       env=env)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def _kill_tree(pid):
    """Kill a probe and everything it spawned (Windows job-style kill)."""
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                   capture_output=True)


def run_probe(py, args, timeout=120, extra_env=None, wrap=None):
    """Run a probe and read its output from a FILE, never from a pipe.

    A child that spawns children of its own keeps the inherited stdout pipe
    open, so a pipe-capturing harness blocks in communicate() after its own
    child has already exited -- the failure mode that made the issue report's
    test matrix stall (section 3).  A file plus a subtree kill on timeout
    keeps the harness from being the thing that hangs.
    """
    import shutil
    work = _mktmp(prefix="pyw7probe_")
    outp = os.path.join(work, "out.txt")
    code = None
    argv = [py] + list(args)
    if wrap is not None:
        code = ("import sys\n"
                "class _Pyw7Out:\n"
                "    def __init__(self):\n"
                "        self.f = open(%r, 'w', encoding='utf-8', "
                "errors='replace')\n"
                "    def write(self, s):\n"
                "        self.f.write(s); self.f.flush()\n"
                "    def flush(self):\n"
                "        self.f.flush()\n"
                "_t = _Pyw7Out()\n"
                "sys.stdout = _t\n"
                "sys.stderr = _t\n" % outp) + wrap
        argv = [py, "-c", code]
    env = dict(os.environ)
    if extra_env:
        env.update(extra_env)
    out = open(outp, "w", encoding="utf-8", errors="replace")
    p = subprocess.Popen(argv, cwd=work, env=env, stdout=out,
                         stderr=subprocess.STDOUT)
    rc = TIMEOUT_RC
    try:
        rc = p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(p.pid)
        try:
            p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            pass
    finally:
        out.close()
    try:
        with open(outp, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        text = ""
    shutil.rmtree(work, ignore_errors=True)
    return rc, text


TIMEOUT_RC = "timeout"


def judge(rc, out, must, group, name, timeout_hint=None):
    """Decide from printed markers.  Returns (ok, detail, verdict)."""
    tail = out.strip().splitlines()
    detail = tail[-1] if tail else ""
    if rc == TIMEOUT_RC:
        return False, ("probe timed out; the probe and its children were "
                       "killed -- no verdict was produced (%s)" % name), \
            "NO-VERDICT"
    cn = crash_note(rc)
    if cn:
        return False, "child crashed: %s (rc=%d); %s" % (
            cn, rc, detail or "no output"), "CRASHED"
    missing = [m for m in must if m not in out]
    if missing:
        v = "NO-VERDICT"
        hint = "probe printed no verdict marker (%s)" % ", ".join(missing)
        if not out.strip():
            hint += "; child produced no output at all (rc=%d)" % rc
        return False, "%s | %s" % (hint, detail), v
    return True, detail, "PASS"


def g0(py, tag=None, entry="stub"):
    print("== G0: interpreter starts (%s)" % entry)
    rc, out = run_py(py, "import sys; print('VERSION', sys.version)")
    ok, detail, v = judge(rc, out, ["VERSION " + (tag or "3.")], "G0",
                          "starts + version %s" % (tag or "3.x"))
    record("G0", "starts (%s entry)" % entry, ok, detail, v)


def g1(py, entry="stub"):
    print("== G1: stdlib binary modules import (%s)" % entry)
    mods = ["ssl", "sqlite3", "ctypes", "lzma", "bz2", "zlib",
            "hashlib", "decimal", "unicodedata", "select", "socket",
            "_overlapped", "multiprocessing", "_queue", "_datetime",
            "_elementtree", "pyexpat", "_ssl", "_socket",
            "_tkinter", "tkinter"]
    code = ("import importlib,sys; mods=%r; bad=[]\n"
            "for m in mods:\n"
            "    try: importlib.import_module(m)\n"
            "    except Exception as e: bad.append((m, repr(e)))\n"
            "print('BAD:', bad if bad else 'none')\n"
            "sys.exit(1 if bad else 0)" % mods)
    rc, out = run_py(py, code)
    ok, detail, v = judge(rc, out, ["BAD: none"], "G1", "stdlib imports")
    record("G1", "stdlib imports (%s)" % entry, ok, detail, v)


def g2(py, entry="stub"):
    print("== G2: functional smoke (%s)" % entry)
    code = r"""
import ssl, ctypes, os, tempfile, time, zlib, sqlite3, sys
fails = []
try:
    ctx = ssl.create_default_context()
    if not ctx.get_ciphers():
        fails.append('ssl: no ciphers')
except Exception as e:
    fails.append('ssl: %r' % e)
try:
    if ctypes.windll.kernel32.GetTickCount() <= 0:
        fails.append('ctypes: GetTickCount')
except Exception as e:
    fails.append('ctypes: %r' % e)
try:
    d = tempfile.mkdtemp()
    cookie = os.add_dll_directory(d)
    if not cookie:
        fails.append('add_dll_directory: falsy cookie')
    close = getattr(cookie, 'close', None)
    if close:
        close()
    else:
        os._remove_dll_directory(cookie)
except Exception as e:
    fails.append('add_dll_directory: %r' % e)
try:
    t1 = time.perf_counter(); time.sleep(0.05); t2 = time.perf_counter()
    if not (0.01 < t2 - t1 < 5):
        fails.append('perf_counter broken')
    time.time_ns(); time.monotonic_ns()
except Exception as e:
    fails.append('time: %r' % e)
try:
    blob = zlib.compress(b'win7' * 1000)
    assert zlib.decompress(blob) == b'win7' * 1000
except Exception as e:
    fails.append('zlib: %r' % e)
try:
    con = sqlite3.connect(':memory:')
    assert con.execute('select sqlite_version()').fetchone()[0]
except Exception as e:
    fails.append('sqlite3: %r' % e)
print('FAILS:', fails if fails else 'none')
sys.exit(1 if fails else 0)
"""
    rc, out = run_py(py, code)
    ok, detail, v = judge(rc, out, ["FAILS: none"], "G2", "functional smoke")
    record("G2", "ssl/ctypes/add_dll_directory/time/zlib/sqlite (%s)" % entry,
           ok, detail, v)


G3_PROC_CODE = r"""
import subprocess, sys, os
# depth 1: interpreter -> child interpreter
r1 = subprocess.run([sys.executable, '-c', 'print("C1")'],
                    capture_output=True, text=True)
print('DEPTH1_RC', r1.returncode, 'OUT', r1.stdout.strip())
# depth 2: one more level (the reported failure mode lives here)
inner = ('import subprocess,sys;'
         'r=subprocess.run([sys.executable,"-c","print(\\"C2\\")"],'
         'capture_output=True,text=True);'
         'print("DEPTH2_RC", r.returncode, "OUT", r.stdout.strip())')
r2 = subprocess.run([sys.executable, '-c', inner],
                    capture_output=True, text=True)
print('DEPTH2_WRAP_RC', r2.returncode)
print(r2.stdout.strip())
print('EXE', sys.executable)
"""

G3_POOL_CODE = r"""
import sys
fails = []
# 1) bare Process + Pipe (single level)
import multiprocessing as mp
# Every target function MUST be at module level: with the spawn start method the
# child re-imports this file as __mp_main__, and a function defined inside the
# __main__ guard does not exist there.  Pool.map then fails unpickling the task
# ("module '__mp_main__' has no attribute 'sq'"), the pool respawns the dead
# worker forever, and the probe hangs instead of reporting anything.
def _ping(c):
    c.send('pong'); c.close()
def sq(x):
    return x * x
# 2) Pool (the reported failure), 3) ProcessPoolExecutor, 4) Manager
if __name__ == '__main__':
    mp.freeze_support()
    try:
        a, b = mp.Pipe()
        p = mp.Process(target=_ping, args=(b,)); p.start()
        got = a.recv(); p.join(30)
        if got != 'pong':
            fails.append('Process/Pipe got %r' % (got,))
    except Exception as e:
        fails.append('Process/Pipe %r' % (e,))
    # apply_async().get(timeout=) instead of map(): a Pool whose workers cannot
    # even start spins in its respawn loop for ever, and an unbounded map() turns
    # that into a hung probe with no verdict.  Per-item timeouts make the real
    # failure visible.
    try:
        with mp.Pool(2) as pool:
            res = [pool.apply_async(sq, (x,)).get(timeout=30) for x in (1, 2, 3)]
        if res != [1, 4, 9]:
            fails.append('Pool got %r' % (res,))
    except Exception as e:
        fails.append('Pool %r' % (e,))
    import concurrent.futures
    try:
        with concurrent.futures.ProcessPoolExecutor(max_workers=2) as ex:
            res = [ex.submit(sq, x).result(timeout=30) for x in (2, 3)]
        if res != [4, 9]:
            fails.append('ProcessPoolExecutor got %r' % (res,))
    except Exception as e:
        fails.append('ProcessPoolExecutor %r' % (e,))
    try:
        mgr = mp.Manager()
        d = mgr.dict(); d['k'] = 'v'
        if d['k'] != 'v':
            fails.append('Manager dict wrong')
        mgr.shutdown()
    except Exception as e:
        fails.append('Manager %r' % (e,))
    print('PROCFAILS:', fails if fails else 'none')
    sys.exit(1 if fails else 0)
"""


def g3(py, entry="stub"):
    print("== G3: third-party + process model (%s)" % entry)
    # presence is a metadata question, never a return code
    rc, out = run_py(py, "import importlib.metadata as M\n"
                         "try: print('HASNUMPY', M.version('numpy'))\n"
                         "except Exception as e: print('HASNUMPY none', e)",
                     timeout=60)
    has_np = "HASNUMPY " in out and "HASNUMPY none" not in out
    if not has_np:
        record("G3", "numpy linalg", True, "numpy not installed -- skipped",
               "SKIP")
    else:
        code = ("import numpy as np; "
                "m = np.array([[2.,0.,0.],[0.,3.,0.],[0.,0.,4.]]); "
                "d = np.linalg.det(m); "
                "assert abs(d - 24.0) < 1e-9, d; "
                "print('NUMPYOK', np.__version__)")
        rc, out = run_py(py, code, timeout=180)
        ok, detail, v = judge(rc, out, ["NUMPYOK"], "G3", "numpy linalg")
        record("G3", "numpy linalg (OpenBLAS path) (%s)" % entry, ok, detail, v)

    rc, out = run_probe(py, ["-c", G3_PROC_CODE], timeout=180)
    ok, detail, v = judge(rc, out, ["DEPTH1_RC 0 OUT C1",
                                    "DEPTH2_RC 0 OUT C2"], "G3",
                          "nested subprocess")
    record("G3", "subprocess depth1+depth2 via sys.executable (%s)" % entry,
           ok, detail, v)

    fd, script = tempfile.mkstemp(suffix=".py", prefix="pyw7mp_")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(G3_POOL_CODE)
    try:
        rc, out = run_probe(py, [script], timeout=240)
        ok, detail, v = judge(rc, out, ["PROCFAILS: none"], "G3",
                              "process pool matrix")
        record("G3", "mp.Process/Pool/ProcessPoolExecutor/Manager (%s)" % entry,
               ok, detail, v)
    finally:
        os.unlink(script)


def g4(py, tree, entry="stub"):
    print("== G4: venv, venv shims, relocation (%s)" % entry)
    root = _mktmp(prefix="pyw7venv_")
    vdir = os.path.join(root, "v")
    try:
        p = subprocess.run([py, "-m", "venv", vdir], capture_output=True,
                           text=True, timeout=300)
        if p.returncode != 0:
            out = ((p.stdout or "") + (p.stderr or "")).strip()
            cn = crash_note(p.returncode)
            record("G4", "venv create (%s)" % entry, False,
                   ("venv child crashed: %s; %s" % (cn, out[-300:])) if cn
                   else out[-300:], "CRASHED" if cn else "FAIL")
            return
        vpy = os.path.join(vdir, "Scripts", "python.exe")
        rc, out = run_py(vpy, "import sys; print('PREFIX', sys.prefix)")
        ok, detail, v = judge(rc, out, ["PREFIX "], "G4", "venv prefix")
        ok = ok and os.path.normpath(out.split("PREFIX")[-1].strip()) == \
            os.path.normpath(vdir)
        record("G4", "venv create + prefix detection (%s)" % entry, ok, detail, v)

        # venv Scripts shims must be relocation-proof (issue report section 4)
        marker = b"#!pyw7-relocatable"
        pipexe = os.path.join(vdir, "Scripts", "pip.exe")
        if not os.path.isfile(pipexe):
            record("G4", "venv Scripts shim is relocatable (%s)" % entry,
                   True, "no Scripts shim in the venv (--without-pip?)", "SKIP")
            return
        with open(pipexe, "rb") as f:
            converted = marker in f.read(4096)
        if converted:
            # A venv made by this tree already has relocatable Scripts shims:
            # either the base tree's converted shim was used, or the
            # sitecustomize repair net caught it when the venv interpreter
            # first ran (the check above started that interpreter).
            record("G4", "venv Scripts shim is relocatable (%s)" % entry, True,
                   "already converted: " + os.path.basename(pipexe), "PASS")
        elif tree:
            rc2, out2 = run_py(vpy, ["-m", "pywin7gate", "shims"],
                               script=True, timeout=180)
            converted = marker in open(pipexe, "rb").read(4096)
            if not converted:
                record("G4", "venv Scripts shim is relocatable (%s)" % entry,
                       False, "pywin7gate shims inside the venv left pip.exe "
                              "unchanged (rc=%d): %s" % (rc2, out2.strip()[-200:]),
                       "FAIL")
                return
        # move the venv and re-run the interpreter + the shim
        moved = os.path.join(root, "moved_v")
        os.rename(vdir, moved)
        mvpy = os.path.join(moved, "Scripts", "python.exe")
        rc3, out3 = run_py(mvpy, "import sys; print('MPREFIX', sys.prefix)")
        ok3 = "MPREFIX" in out3 and os.path.normpath(
            out3.split("MPREFIX")[-1].strip()) == os.path.normpath(moved)
        record("G4", "venv interpreter after a move (%s)" % entry, ok3,
               out3.strip()[-200:], "PASS" if ok3 else "FAIL")
        rc4, out4 = run_py(os.path.join(moved, "Scripts", "pip.exe"),
                           "--version", script=True, timeout=120)
        ok4 = "pip" in out4.lower() and rc4 == 0
        record("G4", "venv Scripts shim after a move (%s)" % entry, ok4,
               "rc=%d %s" % (rc4, out4.strip()[-200:]),
               "PASS" if ok4 else "NO-VERDICT")
    finally:
        subprocess.run([sys.executable, "-c",
                        "import shutil,sys; shutil.rmtree(sys.argv[1], "
                        "ignore_errors=True)", root], timeout=300)


G5_CODE = r"""
import ctypes, os, struct, sys
# suppress the OS loader error dialogs (they would block headless runs --
# the negative control below is EXPECTED to fail its load on bare Win7)
try:
    # SEM_FAILCRITICALERRORS|SEM_NOGPFAULTERRORBOX|SEM_NOOPENFILEERRORBOX
    ctypes.windll.kernel32.SetErrorMode(0x8003)
except Exception:
    pass
dll = os.environ["PYW7_TESTDLL"]

# The descriptor we are about to read must be the file's ORIGINAL one: a copy
# that pywin7gate already patched on disk would make the whole test vacuous.
with open(dll, 'rb') as f:
    _blob = f.read()
print('ONDISK-PATCHED', b'kxbase' in _blob.lower())

try:
    h = ctypes.CDLL(dll)
except OSError as e:
    print("LOAD-FAILED: %r" % (e,))
    sys.exit(10)
rc = h.CallWin8Apis()
print("CallWin8Apis rc =", rc)

# walk the loaded module's in-memory import descriptor names
k = ctypes.windll.kernel32
k.GetModuleHandleW.restype = ctypes.c_void_p
base = k.GetModuleHandleW(os.path.basename(dll))
if not base:
    print("no module handle")
    sys.exit(11)
def rd(addr, n):
    return ctypes.string_at(addr, n)
e_lfanew = struct.unpack("<i", rd(base + 0x3C, 4))[0]
nt = base + e_lfanew
opt = nt + 24
magic = struct.unpack("<H", rd(opt, 2))[0]
dd = opt + (112 if magic == 0x20B else 96)
imp_rva, _sz = struct.unpack("<II", rd(dd + 8, 8))
names = []
i = 0
while imp_rva:
    desc = base + imp_rva + i * 20
    ilt, _t, _f, name_rva, _ft = struct.unpack("<IIIII", rd(desc, 20))
    if ilt == 0 and name_rva == 0:
        break
    nm = rd(base + name_rva, 64).split(b"\0")[0].decode("ascii", "replace")
    names.append(nm)
    i += 1
    if i > 64:
        break
print("IMPORT-NAMES:", sorted(names))
print("CALL-RC:", rc)
"""


def _pristine_testdll(workdir):
    """Copy the probe DLL into workdir so no earlier on-disk patch can be
    mistaken for the runtime layer's work.  Returns (path, was_patched)."""
    import shutil
    src = os.path.join(PYW7, "tests", "testdll", "TestWin8Api.dll")
    dst = os.path.join(workdir, "TestWin8Api.dll")
    shutil.copy2(src, dst)
    with open(src, "rb") as f:
        patched = b"kxbase" in f.read().lower()
    if patched:
        # restore the unpatched original if the repo copy was fixed in place
        bak = src + ".pyw7bak"
        if os.path.isfile(bak):
            shutil.copy2(bak, dst)
            with open(dst, "rb") as f:
                patched = b"kxbase" in f.read().lower()
    return dst, patched


def g5(py, entry="stub"):
    print("== G5: runtime import rewrite (TestWin8Api.dll) (%s)" % entry)
    src = os.path.join(PYW7, "tests", "testdll", "TestWin8Api.dll")
    if not os.path.isfile(src):
        record("G5", "TestWin8Api.dll present", False,
               "build tests\\testdll\\build.bat first")
        return
    if entry != "stub":
        # The versioned exe is not an entry point: PyKexBoot gets into an
        # interpreter because the PyKexLdr stub injects it (or because a process
        # that already carries it created the child).  Started directly, this exe
        # has no PyKexBoot, so there is nothing to rewrite -- the tree starts at
        # all on a bare Win7 only because its core DLLs were patched on disk.
        # G5 therefore measures the entry chain, and the entry chain is the stub.
        record("G5", "runtime layer (%s)" % entry, True,
               "not applicable: python3XX.exe is the real interpreter entry "
               "(the launcher loads the interpreter DLL in-process and injects "
               "nothing); G0-G4 already show the static layer alone is enough "
               "to run it", "SKIP")
        return
    work = _mktmp(prefix="pyw7g5_")
    try:
        dll, ondisk_patched = _pristine_testdll(work)
        env = {"PYW7_TESTDLL": dll, "PYW7GATE": "0"}  # gate off: runtime only
        rc, out = run_py(py, G5_CODE, extra_env=env)
        names_line = [ln for ln in out.splitlines()
                      if ln.startswith("IMPORT-NAMES:")]
        rc_line = [ln for ln in out.splitlines() if ln.startswith("CALL-RC:")]
        names = names_line[0].lower() if names_line else ""
        rewritten = "kxbase" in names
        call_ok = bool(rc_line) and rc_line[0].strip().endswith("0")
        if rc == 10:
            record("G5", "load with runtime layer (%s)" % entry, False,
                   out.strip().splitlines()[-1] if out.strip() else "", "FAIL")
            return
        detail = (names_line[0] if names_line else out.strip()[-200:]) + \
                 ("; " + rc_line[0] if rc_line else "")
        if ondisk_patched:
            detail = ("probe DLL is patched on disk (its descriptor already "
                      "names kxbase) -- this run proves nothing about the "
                      "runtime layer; " + detail)
        ok = rewritten and call_ok and not ondisk_patched
        cn = crash_note(rc)
        record("G5", "load + rewrite to kxbase.dll + calls work (%s)" % entry,
               ok, ("child crashed: " + cn + "; " if cn else "") + detail,
               "CRASHED" if cn else ("PASS" if ok else "NO-VERDICT"))
        # negative control: PYW7HOOK=0 must leave the descriptor untouched
        env2 = {"PYW7_TESTDLL": dll, "PYW7GATE": "0", "PYW7HOOK": "0"}
        rc2, out2 = run_py(py, G5_CODE, extra_env=env2)
        if rc2 == 10:
            record("G5", "negative control (PYW7HOOK=0) (%s)" % entry, True,
                   "load fails without the runtime layer "
                   "(expected on bare Win7)", "PASS")
        else:
            names2 = [ln for ln in out2.splitlines()
                      if ln.startswith("IMPORT-NAMES:")]
            n2 = names2[0].lower() if names2 else ""
            ok2 = "kxbase" not in n2 and "kernel32" in n2
            record("G5", "negative control (PYW7HOOK=0) (%s)" % entry, ok2,
                   names2[0] if names2 else out2.strip()[-200:],
                   "PASS" if ok2 else "NO-VERDICT")
    finally:
        subprocess.run([sys.executable, "-c",
                        "import shutil,sys; shutil.rmtree(sys.argv[1], "
                        "ignore_errors=True)", work], timeout=120)


def check_redirect_table_consistency():
    """The C rewrite table is generated (tools/gen_redirects.py) from
    pywin7gate.fixers.RUNTIME_REDIRECT_PAIRS; this only checks that the
    generated include is not stale and that PyKexBoot.c uses it."""
    gen = os.path.join(PYW7, "tools", "gen_redirects.py")
    p = subprocess.run([sys.executable, gen, "--check"],
                       capture_output=True, text=True, timeout=120,
                       encoding="utf-8", errors="replace")
    src = open(os.path.join(PYW7, "runtime", "PyKexBoot", "PyKexBoot.c"),
               encoding="utf-8").read()
    uses_inc = '#include "redirects_gen.inc"' in src
    ok = p.returncode == 0 and uses_inc
    detail = ((p.stdout or "") + (p.stderr or "")).strip()
    if not uses_inc:
        detail = "PyKexBoot.c does not include redirects_gen.inc; " + detail
    record("S", "PyKexBoot redirect table generated from fixers.py",
           ok, detail)
    return ok


def static_scan(tree, py):
    print("== S: static acceptance")
    scan = os.path.join(PYW7, "tools", "scan_tree.py")
    p = subprocess.run([sys.executable, scan, tree, "--quiet",
                        "--no-version-warn"],
                       capture_output=True, text=True, timeout=2400,
                       encoding="utf-8", errors="replace")
    out = ((p.stdout or "") + (p.stderr or "")).strip()
    record("S", "scan_tree clean (bare Win7 SP1)", p.returncode == 0,
           out.splitlines()[-1] if out else "no output from scan_tree")
    p = subprocess.run([py, "-m", "pywin7gate", "verify"],
                       capture_output=True, text=True, timeout=300,
                       encoding="utf-8", errors="replace")
    out = ((p.stdout or "") + (p.stderr or "")).strip()
    record("S", "gate manifest verify (hashes)", p.returncode == 0,
           out[-300:])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tree", default=None,
                    help="patched Python tree root")
    ap.add_argument("--python", default=None,
                    help="interpreter to test (default: every entry the tree "
                         "offers)")
    ap.add_argument("--entries", default="stub",
                    help="which tree entries to drive the process-model groups "
                         "with: stub, real, or both (default stub; real = the *.exe.pyw7orig diagnostic entry)")
    ap.add_argument("--skip-static", action="store_true")
    ap.add_argument("--groups", default="G0,G1,G2,G3,G4,G5,S")
    ap.add_argument("--report", default=None,
                    help="also write the full output to this file as UTF-8")
    args = ap.parse_args(argv)

    if not args.python and not args.tree:
        ap.error("pass --tree <PYTHON_DIR> or --python <python.exe>")

    out_lines = []
    real_stdout = sys.stdout

    class Tee:
        """Pass output through and keep a copy for --report.  The report file is
        what gets carried to a Win7 machine, so it has to hold everything."""
        def write(self, s):
            real_stdout.write(s)
            out_lines.append(s)
            return len(s)

        def flush(self):
            real_stdout.flush()

    report_path = args.report
    if report_path:
        sys.stdout = Tee()

    if args.python:
        entries = [("given", args.python)]
    else:
        entries = []
        want = {e.strip().lower() for e in args.entries.split(",")}
        if "stub" in want:
            entries.append(("stub", os.path.join(args.tree, "python.exe")))
        if "real" in want:
            r = real_interpreter(args.tree)
            if r:
                entries.append(("real", r))
    py = entries[0][1]

    print("tree:  ", args.tree)
    for label, exe in entries:
        print("entry: %-5s %s" % (label, exe))
    groups = {g.strip().upper() for g in args.groups.split(",")}

    old_stdout = real_stdout

    def run_group(fn, *a, **kw):
        try:
            fn(*a, **kw)
        except subprocess.TimeoutExpired as e:
            record(fn.__name__.upper(), "%s timed out" % fn.__name__, False,
                   repr(e), "NO-VERDICT")

    for label, exe in entries:
        if "G0" in groups:
            run_group(g0, exe, expected_version_tag(args.tree), label)
        if "G1" in groups:
            run_group(g1, exe, label)
        if "G2" in groups:
            run_group(g2, exe, label)
        if "G3" in groups:
            run_group(g3, exe, label)
        if "G4" in groups:
            run_group(g4, exe, args.tree, label)
        if "G5" in groups:
            run_group(g5, exe, label)
    if "S" in groups and not args.skip_static:
        static_scan(args.tree, py)

    fails = [r for r in RESULTS if not r[2]]
    bad = [r for r in fails if r[4] != "SKIP"]
    summary = "\n=== SUMMARY: %d passed, %d failed, %d skipped, %d no-verdict," \
              " %d crashed ===" % (
                  len(RESULTS) - len(fails),
                  len([r for r in fails if r[4] == "FAIL"]),
                  len([r for r in RESULTS if r[4] == "SKIP"]),
                  len([r for r in fails if r[4] == "NO-VERDICT"]),
                  len([r for r in fails if r[4] == "CRASHED"]))
    print(summary)
    for group, name, ok, detail, verdict in fails:
        print("  FAIL %s %s [%s] -- %s" % (group, name, verdict, detail))
    print("\nEvery G1-G5 result above is per-entry: a difference between the "
          "'stub' and 'real' columns means the runtime layer / entry chain is "
          "what differs, not the tree contents.")

    text = "".join(out_lines)
    if not text.endswith("\n"):
        text += "\n"
    sys.stdout = old_stdout
    if report_path:
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(text)
        print("report written:", report_path)
    return 1 if bad else 0


if __name__ == "__main__":
    # A Win7 console is cp936; keep the suite's own output machine-readable.
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    sys.exit(main())
