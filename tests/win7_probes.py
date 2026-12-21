#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""win7_probes.py -- per-defect probes for the Win7 acceptance report.

test_win7_tree.py answers "is this tree healthy?".  This script answers the
other question: for each numbered defect (W7-01 .. W7-08) in the real-machine
acceptance report, and for the report's §5.1 "the result depends on how it was
run" items, it reproduces the reported situation and prints the evidence needed
to fix or dismiss it -- PE stack reserve, live stack limits, the raw Windows
environment block next to what Python actually reads, ensurepip tracebacks in
Unicode paths, and the exact regrtest output for the open test failures.

Run it on the Win7 target, driven by a host interpreter (NOT the tree under
test -- tools\\win7_check.bat picks one):

    python tests\\win7_probes.py --tree D:\\Code\\PythonWin7\\Python315
    python tests\\win7_probes.py --tree ... --report probes.txt
    python tests\\win7_probes.py --tree ... --only w701,w702

Probes are read-only for the tree (scratch files go to %TEMP%; PYW7_KEEP_TMP=1
keeps them).  Exit code 0 = no FAIL verdict; SKIP and INFO never fail a run.
Output is UTF-8 -- a Win7 console is cp936, so use --report.
"""
import argparse
import atexit
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
_TMPS = []

# A probed child prints these itself; their presence proves it reached its own
# end instead of dying inside the compatibility layer.
BEGIN = "@@PYW7-PROBE-BEGIN@@"
END = "@@PYW7-PROBE-END@@"

CRASH = {
    -1073741819: "0xC0000005 ACCESS_VIOLATION",
    3221225477: "0xC0000005 ACCESS_VIOLATION",
    -1073741824: "0xC00000FD STACK_OVERFLOW",
    3221225472: "0xC00000FD STACK_OVERFLOW",
    -1073741502: "0xC000012D NO_MEMORY",
    -1073741701: "0xC000007B ENTRYPOINT_NOT_FOUND",
    -1073741811: "0xC000000D INVALID_PARAMETER",
    3221225725: "0xC0000409 abort (stack buffer overrun / fastfail)",
}

RESULTS = []
LOG = []


def mktmp(*a, **kw):
    d = tempfile.mkdtemp(*a, **kw)
    _TMPS.append(d)
    return d


@atexit.register
def _cleanup():
    if os.environ.get("PYW7_KEEP_TMP"):
        return
    for d in _TMPS:
        shutil.rmtree(d, ignore_errors=True)


def no_dialog_boxes():
    """Windows error mode is inherited by children: keep an assertion or a
    missing DLL from stopping an unattended run behind a modal dialog."""
    try:
        ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002)   # critical + GP fault
    except Exception:
        pass


def emit(line=""):
    LOG.append(str(line))
    buf = getattr(sys.stdout, "buffer", None)
    if buf is not None:
        buf.write((str(line) + "\n").encode("utf-8", "replace"))
        buf.flush()
    else:
        print(line)


def record(pid, verdict, evidence):
    """verdict: PASS / FAIL / SKIP / INFO.  Only FAIL makes the run fail."""
    RESULTS.append((pid, verdict))
    emit("[%s] %s" % (verdict, pid))
    for line in evidence:
        emit("    " + str(line))


def wrap(body):
    """Put self-reported begin/end markers around a probe body."""
    return "print(%r)\n" % BEGIN + body + "\nprint(%r)\n" % END


def run_child(py, args, timeout=180, env_extra=None, cwd=None):
    """Run an interpreter, capturing stdout+stderr into a file.

    Pipes are not safe here: a child that spawns children keeps the inherited
    pipe open after its own exit, which is what made the report's test matrix
    hang.  A file plus a process-tree kill on timeout is.
    """
    work = mktmp(prefix="pyw7probe_")
    outp = os.path.join(work, "out.txt")
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    # unbuffered: a child that aborts (W7-02) would otherwise lose everything
    # it had already printed, and the evidence is the point of this script.
    env["PYTHONUNBUFFERED"] = "1"
    if env_extra:
        env.update(env_extra)
    argv = [py] + list(args)
    with open(outp, "wb") as out:
        try:
            p = subprocess.Popen(argv, stdout=out, stderr=subprocess.STDOUT,
                                 env=env, cwd=cwd)
        except OSError as exc:
            return None, "spawn failed: %s" % exc
    timed_out = False
    try:
        rc = p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)],
                       capture_output=True)
        try:
            rc = p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            rc = None
    data = open(outp, "rb").read().decode("utf-8", "replace")
    if timed_out:
        data += "\n<harness: timed out after %ss>" % timeout
    return rc, data


def outcome(rc, data):
    """Classify a child run: OK / CRASHED / TIMEOUT / NO-VERDICT."""
    if rc is None:
        return "TIMEOUT"
    if rc in CRASH:
        return "CRASHED " + CRASH[rc]
    if END in data:
        return "OK"
    return "NO-VERDICT rc=%s" % rc


def pe_stack(path):
    """SizeOfStackReserve/Commit of a PE file (the launcher stack fix)."""
    try:
        with open(path, "rb") as f:
            blob = f.read(4096)
        if blob[:2] != b"MZ":
            return None
        off = int.from_bytes(blob[0x3C:0x40], "little")
        if blob[off:off + 4] != b"PE\0\0":
            return None
        opt = off + 24
        magic = int.from_bytes(blob[opt:opt + 2], "little")
        if magic == 0x20B:                     # PE32+: 64-bit size fields
            width, base = 8, opt + 72
        elif magic == 0x10B:                   # PE32: 32-bit size fields
            width, base = 4, opt + 72
        else:
            return None
        return {"reserve": int.from_bytes(blob[base:base + width], "little"),
                "commit": int.from_bytes(blob[base + width:base + 2 * width],
                                        "little")}
    except OSError:
        return None


def regrtest(py, names, timeout=900, extra=None):
    args = ["-m", "test"] + list(extra or []) + ["-q"] + list(names)
    rc, out = run_child(py, args, timeout=timeout)
    tail = [l for l in out.splitlines()
            if re.search(r"Tests result|FAIL|ERROR|SKIP|0xC0|assert|Aborted", l)]
    return rc, out, (tail or out.splitlines()[-25:])


def has_test(tree, name):
    """True when the stdlib regression suite has this test (module or package)."""
    base = os.path.join(tree, "Lib", "test")
    return (os.path.isfile(os.path.join(base, name + ".py"))
            or os.path.isfile(os.path.join(base, name, "__init__.py")))


def failed_names(py, name, timeout=900):
    """Re-run a failing test verbosely and return its failing case names.

    regrtest -q only says the file failed; the case names are what tells a
    Win7-layer defect apart from an upstream test failure.
    """
    rc, out = run_child(py, ["-m", "test", "-v", name], timeout=timeout)
    return [l for l in out.splitlines()
            if re.match(r"^(FAIL|ERROR): ", l)], out


STACK_LIMITS_HELPERS = r'''
import ctypes
def _dyn(mod, name):
    """Look a function up the way an application does at run time (GetProcAddress
    on a module handle) -- that is the path the static import rewriting does NOT
    cover, so its answer is worth recording separately."""
    try:
        dll = ctypes.windll[mod] if mod == "kernel32" else ctypes.CDLL(mod + ".dll")
    except OSError:
        return None
    try:
        return getattr(dll, name)
    except AttributeError:
        return None
def stack_limits():
    for mod in ("kernel32", "kxbase", "pykexshim"):
        fn = _dyn(mod, "GetCurrentThreadStackLimits")
        if fn is not None:
            lo = ctypes.c_void_p(); hi = ctypes.c_void_p()
            ok = fn(ctypes.byref(lo), ctypes.byref(hi))
            span = (hi.value - lo.value) if ok else -1
            return mod, bool(ok), span
    return None, False, -1
'''


# ---------------------------------------------------------------- W7-01
def probe_w701(tree, py):
    """Deep C recursion: test_call / test_descr / test_isinstance (0xC00000FD)."""
    ev = []
    for fn in sorted(os.listdir(tree)):
        if re.match(r"(?i)^python(\.exe|w\.exe|3\d+t?\.dll)$", fn):
            info = pe_stack(os.path.join(tree, fn))
            if info:
                ev.append("%-16s stack reserve=%d commit=%d"
                          % (fn, info["reserve"], info["commit"]))
    body = STACK_LIMITS_HELPERS + r"""
import sys, threading
mod, ok, span = stack_limits()
print("GetCurrentThreadStackLimits via %s ok=%s usable_KiB=%s"
      % (mod, ok, span // 1024 if span > 0 else -1))
print("threading.stack_size() =", threading.stack_size())
"""
    rc, out = run_child(py, ["-c", wrap(body)], timeout=120)
    ev.extend(out.splitlines()[:8])
    ev.append("child " + outcome(rc, out))
    rc, out, tail = regrtest(py, ["test_call", "test_descr", "test_isinstance"])
    ev.extend(tail)
    ok = "Tests result: SUCCESS" in out and "STACK_OVERFLOW" not in out
    record("W7-01 stack reserve + deep recursion tests",
           "PASS" if ok else "FAIL", ev + ["regrtest rc=%s" % rc])


# ---------------------------------------------------------------- W7-02
def probe_w702(tree, py):
    """3.15 thread-state stack protection assertion (CRT dialog + abort)."""
    body = STACK_LIMITS_HELPERS + r"""
mod, ok, span = stack_limits()
print("stack limits via %s usable_MiB=%s" % (mod, span / 1048576.0 if span > 0 else -1))
import _testinternalcapi as t
fn = getattr(t, "test_threadstate_set_stack_protection", None)
if fn is None:
    print("SET_STACK_PROTECTION: not available in this CPython")
else:
    try:
        fn()
        print("SET_STACK_PROTECTION: OK")
    except BaseException as exc:
        print("SET_STACK_PROTECTION: ERROR", repr(exc))
"""
    rc, out = run_child(py, ["-c", wrap(body)], timeout=120)
    verdict = outcome(rc, out)
    ev = out.splitlines()[:8] + ["child " + verdict]
    if "SET_STACK_PROTECTION: not available" in out:
        record("W7-02 _testinternalcapi stack protection", "SKIP", ev)
    else:
        record("W7-02 _testinternalcapi stack protection",
               "PASS" if ("SET_STACK_PROTECTION: OK" in out and verdict == "OK")
               else "FAIL", ev)
    if has_test(tree, "test_capi"):
        rc, out, tail = regrtest(py, ["test_capi"], timeout=900)
        record("W7-02 regrtest test_capi",
               "PASS" if "Tests result: SUCCESS" in out else "FAIL",
               tail + ["regrtest rc=%s" % rc])


# ---------------------------------------------------------------- W7-03
def probe_w703(tree, py):
    """The entry stub must not delete or corrupt configuration env vars."""
    work = mktmp(prefix="pyw7env_")
    with open(os.path.join(work, "shadow.py"), "w", encoding="utf-8") as f:
        f.write("SHADOW = 'seen'\n")
    start = os.path.join(work, "startup.py")
    with open(start, "w", encoding="utf-8") as f:
        f.write("import sys\nsys.stderr.write('STARTUP-RAN\\n')\n")
    body = r"""
import os
print("PYTHONPATH=", os.environ.get("PYTHONPATH"))
try:
    import shadow
    print("SHADOW=", shadow.SHADOW)
except ImportError as exc:
    print("SHADOW= import failed:", exc)
print("PYTHONHOME=", os.environ.get("PYTHONHOME"))
print("PYTHONSTARTUP=", os.environ.get("PYTHONSTARTUP"))
"""
    env = {"PYTHONPATH": work, "PYTHONSTARTUP": start}
    rc, out = run_child(py, ["-c", wrap(body)], timeout=60, env_extra=env)
    ok = "SHADOW= seen" in out and ("PYTHONPATH= " + work) in out
    record("W7-03 PYTHONPATH reaches the interpreter",
           "PASS" if ok else "FAIL",
           out.splitlines()[:6] + ["child " + outcome(rc, out)])
    rc, out = run_child(py, ["-c", wrap(body)], timeout=60,
                        env_extra=dict(env, PYTHONHOME=tree))
    ok2 = (("PYTHONHOME= " + tree) in out and ("PYTHONSTARTUP= " + start) in out
           and "SHADOW= seen" in out)
    record("W7-03 PYTHONHOME/PYTHONSTARTUP preserved", "PASS" if ok2 else "FAIL",
           out.splitlines()[:6] + ["child " + outcome(rc, out)])
    rc, out = run_child(py, ["-c", wrap(body)], timeout=60,
                        env_extra=dict(env, PYW7_HERMETIC="1"))
    cleared = "PYTHONPATH= None" in out
    record("W7-03 PYW7_HERMETIC=1 opts into clearing",
           "PASS" if cleared else "INFO",
           out.splitlines()[:4] + ["hermetic clearing "
                                   + ("confirmed" if cleared else "NOT active")])


# ---------------------------------------------------------------- W7-04
UNICODE_VALUES = {
    "PYW7T_CJK": "中文",
    "PYW7T_GREEK": "λόγος",
    "PYW7T_LATIN1": "café",
    "PYW7T_EMOJI": "snake\U0001F409end",
    "PYW7T_MIXED": "\u20ac123\u00e4\u00f6\u00fc",
}

ENVREAD_BODY = r"""
import ctypes, os
from ctypes import wintypes
NAMES = __NAMES__
k32 = ctypes.windll.kernel32
k32.GetModuleHandleW.restype = ctypes.c_void_p
k32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
k32.GetCurrentProcess.restype = ctypes.c_void_p
k32.K32GetModuleFileNameExW.restype = wintypes.DWORD
k32.K32GetModuleFileNameExW.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                        ctypes.c_wchar_p, ctypes.c_int]
k32.GetEnvironmentVariableW.restype = wintypes.DWORD
k32.GetEnvironmentVariableW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p,
                                        wintypes.DWORD]
k32.GetEnvironmentStringsW.restype = ctypes.c_void_p
k32.FreeEnvironmentStringsW.argtypes = [ctypes.c_void_p]
def cps(s):
    return "None" if s is None else " ".join("U+%04X" % ord(c) for c in s)
def via_api(name):
    buf = ctypes.create_unicode_buffer(4096)
    got = k32.GetEnvironmentVariableW(name, buf, 4096)
    return buf.value if got else None
def raw_block():
    p = k32.GetEnvironmentStringsW()
    if not p:
        return ["<GetEnvironmentStringsW returned NULL>"]
    out, off = [], 0
    try:
        while True:
            s = ctypes.wstring_at(p + off * 2)
            if not s:
                break
            out.append(s)
            off += len(s) + 1
    except Exception as exc:
        out.append("<raw block error: %r>" % (exc,))
    k32.FreeEnvironmentStringsW(p)
    return out
def module_of(dll):
    h = k32.GetModuleHandleW(dll)
    if not h:
        return "not loaded"
    buf = ctypes.create_unicode_buffer(32768)
    n = k32.K32GetModuleFileNameExW(k32.GetCurrentProcess(), h, buf, 32768)
    return buf.value if n else "<name unavailable>"
print("UCRTBASE=", module_of("ucrtbase.dll"))
print("COREDLL=", module_of("__CORE__"))
ucrt = None
try:
    ucrt = ctypes.CDLL("ucrtbase.dll")
    ucrt._wgetenv.restype = ctypes.c_wchar_p
    ucrt._wgetenv.argtypes = [ctypes.c_wchar_p]
except OSError as exc:
    print("UCRT=", "load error %r" % (exc,))
for line in raw_block():
    if line.startswith("PYW7T_"):
        print("RAWENTRY", line)
for name in NAMES:
    crt = ucrt._wgetenv(name) if ucrt is not None else None
    print("CHECK", name)
    print("   os.environ    :", cps(os.environ.get(name)))
    print("   GetEnvVarW    :", cps(via_api(name)))
    print("   ucrt _wgetenv :", cps(crt))
"""


def env_body(names, core_dll):
    return (ENVREAD_BODY.replace("__NAMES__", repr(sorted(names)))
            .replace("__CORE__", core_dll))


def env_divergence(lines, values):
    """Compare what os.environ shows against what the parent set."""
    bad = []
    for name, want in values.items():
        want_cps = " ".join("U+%04X" % ord(c) for c in want)
        seen = {}
        for i, line in enumerate(lines):
            if line.strip() == "CHECK " + name:
                for sub in lines[i + 1:i + 4]:
                    key = sub.strip().split(":", 1)[0]
                    val = sub.split(":", 1)[1].strip() if ":" in sub else ""
                    if "os.environ" in key:
                        seen["os.environ"] = val
                    elif "GetEnvVarW" in key:
                        seen["GetEnvironmentVariableW"] = val
                    elif "_wgetenv" in key:
                        seen["_wgetenv"] = val
        if seen.get("os.environ") != want_cps:
            bad.append("%s set=[%s] %s" % (name, want_cps,
                                           " ".join("%s=[%s]" % kv
                                                    for kv in sorted(seen.items()))))
    return bad


def probe_w704(tree, py, driver):
    """Non-ASCII environment values through the custom entry (report: emoji -> ??)."""
    env = dict(UNICODE_VALUES)
    core = next((m.group(1) + ".dll" for f in os.listdir(tree)
                 if (m := re.match(r"(?i)^(python3\d+t?)\.dll$", f))), "python3.dll")
    body = env_body(UNICODE_VALUES, core)
    rc, out = run_child(py, ["-c", wrap(body)], timeout=120, env_extra=env)
    verdict = outcome(rc, out)
    lines = out.splitlines()
    ev = [l for l in lines
          if l.startswith(("UCRTBASE=", "COREDLL=", "UCRT=", "RAWENTRY"))]
    bad = env_divergence(lines, UNICODE_VALUES)
    ev += ["DIVERGED " + b for b in bad]
    ev.append("child " + verdict)
    record("W7-04 Unicode environment values",
           "PASS" if (not bad and verdict == "OK") else "FAIL", ev)
    if driver and os.path.isfile(driver) and os.path.abspath(driver) != os.path.abspath(py):
        rc2, out2 = run_child(driver, ["-c", wrap(body)], timeout=120, env_extra=env)
        bad2 = env_divergence(out2.splitlines(), UNICODE_VALUES)
        record("W7-04 control through the driver interpreter", "INFO",
               ["same probe without the compatibility layer: "
                + ("clean" if not bad2 else "; ".join(bad2))])


# ---------------------------------------------------------------- W7-05
def probe_w705(tree, py):
    """os.getppid() (Pss* implemented by PyKexShim since 0.2.1)."""
    me = os.getpid()
    body = r"""
import ctypes, os
print("getppid=", os.getppid())
print("ownpid=", os.getpid())
k32 = ctypes.windll.kernel32
print("PyKexShim loaded:", bool(k32.GetModuleHandleW("PyKexShim.dll")))
print("KxBase loaded:", bool(k32.GetModuleHandleW("KxBase.dll")))
print("PyKexBoot loaded:", bool(k32.GetModuleHandleW("PyKexBoot.dll")))
"""
    rc, out = run_child(py, ["-c", wrap(body)], timeout=60)
    lines = out.splitlines()
    got = None
    for line in lines:
        m = re.search(r"getppid=\s*(-?\d+)", line)
        if m:
            got = int(m.group(1))
    inner = r"""
import os, subprocess, sys
out = subprocess.run([sys.executable, "-c",
                      "import os; print('inner ppid=', os.getppid())"],
                     capture_output=True, text=True, encoding="utf-8")
print("outer ppid=", os.getppid(), "outer pid=", os.getpid())
print((out.stdout or out.stderr).strip())
"""
    rc2, out2 = run_child(py, ["-c", wrap(inner)], timeout=120)
    nested = [l for l in out2.splitlines() if "ppid" in l]
    record("W7-05 os.getppid() returns the real parent",
           "PASS" if got == me else "FAIL",
           lines + ["harness pid=%d, getppid reported %s" % (me, got),
                    "child " + outcome(rc, out)]
           + ["nested: " + l for l in nested]
           + ["nested child " + outcome(rc2, out2)])


# ---------------------------------------------------------------- W7-06
def probe_w706(tree, py):
    """venv/ensurepip in non-ASCII paths; activate.bat with shell metachars."""
    work = mktmp(prefix="pyw7venv_")
    cases = [
        ("ascii space", os.path.join(work, "ven v1")),
        ("greek", os.path.join(work, "\u03b1\u03b2 test")),
        ("emoji", os.path.join(work, "\u865a\u62df\u73af\u5883\U0001F40D")),
        ("ampersand", os.path.join(work, "a&b(c)")),
    ]
    for label, target in cases:
        shutil.rmtree(target, ignore_errors=True)
        rc, out = run_child(py, ["-m", "venv", target], timeout=900)
        scripts_py = os.path.join(target, "Scripts", "python.exe")
        ok = rc == 0 and os.path.isfile(scripts_py)
        detail = [] if ok else out.splitlines()[-10:]
        if not ok:
            # split creation from bootstrapping: which half actually fails?
            rc2, out2 = run_child(py, ["-m", "venv", "--without-pip", target],
                                  timeout=300)
            created = os.path.isfile(scripts_py)
            detail.insert(0, "venv --without-pip rc=%s Scripts=%s" % (rc2, created))
            if created:
                rc3, out3 = run_child(scripts_py, ["-m", "ensurepip", "-v"],
                                      timeout=600)
                detail.append("ensurepip -v rc=%s" % rc3)
                detail += [l for l in out3.splitlines()
                           if re.search(r"Error|Traceback|FileNotFound|UnicodeDecode",
                                        l)][-8:]
        record("W7-06 venv in %s path" % label, "PASS" if ok else "FAIL",
               detail + ["target=%s rc=%s" % (target, rc)])
        if ok and label == "ampersand":
            # drive activate.bat from a batch file: quoting it inside
            # `cmd /c "..."` would test our shell escaping, not the activation
            act = os.path.join(target, "Scripts", "activate.bat")
            batch = os.path.join(work, "run_activate.bat")
            with open(batch, "w", encoding="mbcs", newline="\r\n") as f:
                f.write("@echo off\r\n")
                f.write('call "%s"\r\n' % act)
                f.write('"%s" -c "import sys;print(sys.prefix)"\r\n' % scripts_py)
            p = subprocess.run(["cmd", "/c", batch], capture_output=True,
                               text=True, encoding="utf-8", errors="replace",
                               timeout=180)
            norm = lambda s: (s or "").replace("\\", "/").lower()
            record("W7-06 activate.bat with `&` in the venv path",
                   "PASS" if p.returncode == 0 and norm(target) in norm(p.stdout)
                   else "FAIL",
                   [norm(p.stdout).strip(), (p.stderr or "").strip()])

    # `%` and `^` in a venv path: cmd.exe itself cannot survive them, stock
    # CPython fails the same way, so this is a baseline fact, not a defect.
    for label, name in (("percent", "a100%b"), ("caret", "a^b")):
        target = os.path.join(work, name)
        rc, out = run_child(py, ["-m", "venv", target], timeout=300)
        scripts_py = os.path.join(target, "Scripts", "python.exe")
        ok = rc == 0 and os.path.isfile(scripts_py)
        if ok:
            act = os.path.join(target, "Scripts", "activate.bat")
            batch = os.path.join(work, "run_act_%s.bat" % label)
            with open(batch, "w", encoding="mbcs", newline="\r\n") as f:
                f.write("@echo off\r\n")
                f.write('call "%s"\r\n' % act)
                f.write('"%s" -c "import sys;print(sys.prefix)"\r\n' % scripts_py)
            p = subprocess.run(["cmd", "/c", batch], capture_output=True,
                               text=True, encoding="utf-8", errors="replace",
                               timeout=180)
            record("W7-06 venv in a %s path (cmd.exe baseline)" % label, "INFO",
                   ["venv rc=%s, activation rc=%s" % (rc, p.returncode),
                    (p.stderr or "").strip()[:120]])
        else:
            record("W7-06 venv in a %s path (cmd.exe baseline)" % label, "INFO",
                   ["venv rc=%s (creation already fails)" % rc,
                    out.splitlines()[-2:]])


# ---------------------------------------------------------------- W7-07
def probe_w707(tree, py):
    """shcore/DPI, external inspection, sampling profiler."""
    body = r"""
import ctypes
for name in ("shcore", "dwmapi", "user32"):
    try:
        ctypes.OleDLL(name)
        print(name, "loadable")
    except OSError as exc:
        print(name, "MISSING", exc)
print("user32.GetProcessDpiAwareness:",
      hasattr(ctypes.windll.user32, "GetProcessDpiAwareness"))
"""
    rc, out = run_child(py, ["-c", wrap(body)], timeout=60)
    record("W7-07 DPI API availability", "INFO",
           out.splitlines() + ["child " + outcome(rc, out)])
    rc, out, tail = regrtest(py, ["test_idle"], timeout=900)
    hidpi_fail = "test_fix_win_hidpi" in out and "shcore" in out
    record("W7-07 idlelib HiDPI test skips without shcore",
           "PASS" if not hidpi_fail else "FAIL",
           [l for l in tail if re.search(r"hidpi|shcore|Tests result", l, re.I)]
           + ["regrtest rc=%s" % rc])
    for name in ("test_external_inspection", "test_profiling"):
        if not has_test(tree, name):
            record("W7-07 regrtest %s" % name, "SKIP", ["not in this CPython"])
            continue
        rc, out, tail = regrtest(py, [name], timeout=900)
        if "Tests result: SUCCESS" in out:
            record("W7-07 regrtest %s" % name, "PASS",
                   tail + ["regrtest rc=%s" % rc])
            continue
        # A test whose outcome depends on the harness it runs in is not a defect
        # of the tree: test_external_inspection counts threads and expects
        # exactly two, while the regrtest worker on Windows starts a third one
        # (WindowsLoadTracker._update_load).  Same file under plain unittest
        # settles it.
        rc2, out2 = run_child(py, ["-m", "unittest", "test." + name],
                              timeout=900)
        clean = "OK" in out2 and "FAILURES" not in out2 and "ERRORS" not in out2
        evidence = tail + ["regrtest rc=%s, unittest rc=%s" % (rc, rc2),
                           "under unittest: " + ("clean" if clean else "also fails")]
        record("W7-07 regrtest %s (harness control)" % name,
               "PASS" if clean else "FAIL", evidence)


# ---------------------------------------------------------------- W7-08
def probe_w708(tree, py):
    """Delivery entries: stub in charge, untouched CPython exe set aside."""
    names = os.listdir(tree)
    stubs = [f for f in names if f.lower() in ("python.exe", "pythonw.exe")]
    originals = sorted(f for f in names
                       if re.match(r"(?i)^python3\d+t?\.exe(\.pyw7orig)?$", f))
    ev = ["entries: " + ", ".join(stubs + originals)]
    stub = os.path.join(tree, "python.exe")
    if os.path.isfile(stub):
        rc, out = run_child(stub, ["--version"], timeout=60)
        ev.append("python.exe --version -> rc=%s %s" % (rc, out.strip()[:80]))
    scratch = mktmp(prefix="pyw7gui_")
    target = os.path.join(scratch, "gui.txt")
    gui = os.path.join(tree, "pythonw.exe")
    ok_gui = False
    if os.path.isfile(gui):
        rc, out = run_child(
            gui, ["-c", "import sys;"
                        "open(sys.argv[1],'w',encoding='utf-8').write('GUI-OK')",
                  target], timeout=60)
        ok_gui = (os.path.isfile(target)
                  and open(target, encoding="utf-8").read() == "GUI-OK")
        ev.append("pythonw.exe wrote a file: %s (rc=%s)" % (ok_gui, rc))
    for f in originals:
        if f.endswith(".pyw7orig"):
            rc, out = run_child(os.path.join(tree, f), ["--version"], timeout=60)
            ev.append("%s --version -> %s %s"
                      % (f, CRASH.get(rc, "rc=%s" % rc), out.strip()[:60]))
            ev.append("(the untouched entry has no boot layer; a crash there is "
                      "exactly why it is not a delivery entry)")
    ok = ("python.exe" in stubs and "pythonw.exe" in stubs and ok_gui
          and all(f.endswith(".pyw7orig") for f in originals))
    record("W7-08 entry isolation", "PASS" if ok else "FAIL", ev)


# ------------------------------------------------------- report §5.1 / §5.2
def probe_s51(tree, py):
    """Results that changed between serial and parallel runs (math.fma, ctypes).

    The report could not call these stable failures, so the probe's job is to
    say whether the two modes still disagree.
    """
    for name in ("test_math", "test_ctypes"):
        if not has_test(tree, name) and not os.path.isdir(
                os.path.join(tree, "Lib", "test", name)):
            record("S5.1 %s stability" % name, "SKIP", ["not in this CPython"])
            continue
        results = {}
        for mode, extra in (("serial", []), ("parallel", ["-j2"])):
            rc, out, tail = regrtest(py, [name], timeout=1200, extra=extra)
            summary = [l for l in out.splitlines() if "Tests result" in l]
            bad = [l for l in out.splitlines()
                   if re.search(r"^(FAIL|ERROR):|0xC0|WinError 206", l)]
            results[mode] = (summary or ["rc=%s" % rc], bad[:6])
        same = results["serial"][0] == results["parallel"][0]
        ev = []
        for mode in ("serial", "parallel"):
            ev.append("%s: %s" % (mode, " / ".join(results[mode][0])))
            ev.extend("   " + b for b in results[mode][1])
        record("S5.1 %s serial==parallel" % name,
               "PASS" if (same and "SUCCESS" in " ".join(results["serial"][0]))
               else "FAIL", ev)


def probe_s52(tree, py):
    """Baseline facts behind the report's environment-dependent failures."""
    body = r"""
import locale, os, sys, unittest
try:
    import zoneinfo
    tz = sorted(zoneinfo.available_timezones())[:1]
    print("zoneinfo:", bool(tz), "tzdata:", end=" ")
    try:
        from importlib.metadata import version
        print(version("tzdata"))
    except Exception as exc:
        print("no tzdata distribution (%r)" % (exc,))
except Exception as exc:
    print("zoneinfo:", repr(exc))
for fn in ("listdrives", "listvolumes", "listmounts"):
    try:
        print("os.%s: %d entries" % (fn, len(getattr(os, fn)())))
    except Exception as exc:
        print("os.%s: %r" % (fn, exc))
print("\\\\.\\CON exists:", os.path.exists("\\\\.\\CON"))
for loc in ("Chinese", "Chinese_China.936", "el_GR", "C"):
    try:
        print("setlocale(%r):" % loc, locale.setlocale(locale.LC_ALL, loc))
    except Exception as exc:
        print("setlocale(%r): %r" % (loc, exc))
locale.setlocale(locale.LC_ALL, "")
import ctypes
k32 = ctypes.windll.kernel32
print("GetSystemTimePreciseAsFileTime:",
      bool(k32.GetProcAddress(k32.GetModuleHandleW("kernel32.dll"),
                              b"GetSystemTimePreciseAsFileTime")))
"""
    rc, out = run_child(py, ["-c", wrap(body)], timeout=120)
    record("S5.2 locale / zoneinfo / volume / CON baselines", "INFO",
           out.splitlines() + ["child " + outcome(rc, out)])
    for cmd, label in ((["fsutil.exe", "volume", "list"], "fsutil volume list"),):
        p = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60)
        record("%s (test_os volume setup prerequisite)" % label, "INFO",
               ["rc=%s" % p.returncode, (p.stdout or p.stderr).strip()[:200]])


# ------------------------------------------------------- dynamic API reach
DYN_APIS = [
    "GetCurrentThreadStackLimits", "GetSystemTimePreciseAsFileTime",
    "GetProcessDpiAwareness", "PssCaptureSnapshot", "PssQuerySnapshot",
    "QueryThreadCycleTime", "SetThreadDescription", "WaitOnAddress",
    "InitializeConditionVariable", "GetTickCount64", "SetCoalescableTimer",
    "CreateWaitableTimerExW", "GetLocaleInfoEx", "GetUserDefaultLocaleName",
    "SetProcessDpiAwareness", "SetThreadGroupAffinity", "GetSystemPowerInfo",
]

DYN_MODULES = ["kernel32", "ntdll", "kxbase", "pykexshim", "shcore"]

DYN_BODY = r"""
import ctypes
MODULES = __MODULES__
APIS = __APIS__
handles = {}
for m in MODULES:
    try:
        handles[m] = ctypes.CDLL(m + ".dll")
    except OSError:
        handles[m] = None
print("API                              " + " ".join("%-12s" % m for m in MODULES))
missing = []
for api in APIS:
    row = []
    for m in MODULES:
        h = handles[m]
        if h is None:
            row.append("no-module")
            continue
        try:
            getattr(h, api)
            row.append("yes")
        except AttributeError:
            row.append("NO")
    print("%-32s " % api + " ".join("%-12s" % v for v in row))
    if all(v != "yes" for v in row):
        missing.append(api)
print("UNREACHABLE-BY-DYNAMIC-LOOKUP: %d/%d" % (len(missing), len(APIS)))
for m in missing:
    print("   ", m)
"""


def probe_dynapi(tree, py):
    """Which Win8+ APIs an application can still find with GetProcAddress.

    The gate rewrites import tables, so a statically linked caller gets the Kx
    implementation; a library that probes for a feature at run time asks
    kernel32 directly and sees nothing.  This survey says how wide that gap is.
    """
    body = (DYN_BODY.replace("__MODULES__", repr(DYN_MODULES))
            .replace("__APIS__", repr(DYN_APIS)))
    rc, out = run_child(py, ["-c", wrap(body)], timeout=120)
    lines = out.splitlines()
    unreached = [l for l in lines if l.startswith("UNREACHABLE")]
    record("DYNAPI dynamic lookups (kernel32/ntdll vs Kx/PyKexShim)", "INFO",
           lines + ["child " + outcome(rc, out)] + (unreached or []))


PROBES = ["w701", "w702", "w703", "w704", "w705", "w706", "w707", "w708",
          "s51", "s52", "dynapi"]
FUNCS = {
    "w701": probe_w701, "w702": probe_w702, "w703": probe_w703,
    "w704": probe_w704, "w705": probe_w705, "w706": probe_w706,
    "w707": probe_w707, "w708": probe_w708,
    "s51": probe_s51, "s52": probe_s52, "dynapi": probe_dynapi,
}


def real_os_version():
    """True OS version.  Under a compatibility layer sys.getwindowsversion()
    reports the emulated version (VxKex says 6.2.9200), which would mislabel a
    Win7 run; RtlGetVersion is not affected by that faking."""
    class OSVERSIONINFOEXW(ctypes.Structure):
        _fields_ = [("dwOSVersionInfoSize", ctypes.c_ulong),
                    ("dwMajorVersion", ctypes.c_ulong),
                    ("dwMinorVersion", ctypes.c_ulong),
                    ("dwBuildNumber", ctypes.c_ulong),
                    ("dwPlatformId", ctypes.c_ulong),
                    ("szCSDVersion", ctypes.c_wchar * 128),
                    ("wServicePackMajor", ctypes.c_ushort),
                    ("wServicePackMinor", ctypes.c_ushort),
                    ("wSuiteMask", ctypes.c_ushort),
                    ("wProductType", ctypes.c_ubyte),
                    ("wReserved", ctypes.c_ubyte)]
    v = OSVERSIONINFOEXW()
    v.dwOSVersionInfoSize = ctypes.sizeof(v)
    try:
        if ctypes.windll.ntdll.RtlGetVersion(ctypes.byref(v)) == 0:
            return "%d.%d build %d %s" % (v.dwMajorVersion, v.dwMinorVersion,
                                          v.dwBuildNumber, v.szCSDVersion or "")
    except Exception:
        pass
    return "unknown"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tree", required=True, help="release tree under test")
    ap.add_argument("--python", default=None,
                    help="interpreter to drive the probes with "
                         "(default: <tree>\\python.exe)")
    ap.add_argument("--only", default=",".join(PROBES))
    ap.add_argument("--report", default=None, help="write UTF-8 report here")
    args = ap.parse_args()

    no_dialog_boxes()
    tree = os.path.abspath(args.tree)
    if not os.path.isdir(tree):
        print("no such tree:", tree)
        return 2
    py = args.python or os.path.join(tree, "python.exe")
    if not os.path.isfile(py):
        print("no such interpreter:", py)
        return 2

    emit("PythonWin7 defect probes -- %s" % time.strftime("%Y-%m-%d %H:%M:%S"))
    emit("tree=%s" % tree)
    emit("probed interpreter=%s   driver=%s (%s)"
         % (py, sys.executable, sys.version.split()[0]))
    w = sys.getwindowsversion()
    emit("real windows (RtlGetVersion): %s" % real_os_version())
    emit("driver's own view: %d.%d build=%d sp=%r"
         % (w.major, w.minor, w.build, w.service_pack))
    tree_ver = r"""
import ctypes, sys
class V(ctypes.Structure):
    _fields_ = [("s", ctypes.c_ulong), ("a", ctypes.c_ulong), ("b", ctypes.c_ulong),
                ("c", ctypes.c_ulong), ("d", ctypes.c_ulong), ("e", ctypes.c_wchar * 128)]
v = V(); v.s = ctypes.sizeof(v)
ctypes.windll.ntdll.RtlGetVersion(ctypes.byref(v))
print("tree view: RtlGetVersion %d.%d build %d %s" % (v.a, v.b, v.c, v.e))
w = sys.getwindowsversion()
print("tree view: getwindowsversion %d.%d build %d sp=%r" % (w.major, w.minor, w.build, w.service_pack))
"""
    rc, out = run_child(py, ["-c", wrap(tree_ver)], timeout=60)
    emit("\n".join(l for l in out.splitlines()[1:] if not l.startswith("@@")))
    emit("")

    for pid in [p.strip().lower() for p in args.only.split(",") if p.strip()]:
        fn = FUNCS.get(pid)
        if not fn:
            emit("unknown probe: %s" % pid)
            continue
        emit("=== %s ===" % pid.upper())
        try:
            if pid == "w704":
                fn(tree, py, sys.executable)
            else:
                fn(tree, py)
        except Exception as exc:            # a broken probe is itself a finding
            record(pid.upper() + " harness", "FAIL", ["exception: %r" % exc])
        emit("")

    counts = {}
    for pid, verdict in RESULTS:
        key = pid.split()[0].lower()
        counts.setdefault(key, {}).setdefault(verdict, 0)
        counts[key][verdict] += 1
    emit("summary: " + json.dumps(counts, sort_keys=True, ensure_ascii=False))
    emit("verdicts: " + ", ".join("%s=%s" % (p.replace(" ", "_"), v)
                                  for p, v in RESULTS))
    fails = [p for p, v in RESULTS if v == "FAIL"]
    emit("FAIL count: %d" % len(fails))
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            f.write("\n".join(LOG) + "\n")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
