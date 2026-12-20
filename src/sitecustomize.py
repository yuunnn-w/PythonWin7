# pywin7gate bootstrap -- installed into Lib\ by build_pack.py.
# Keeps startup cheap and bulletproof: any failure here must not break
# the interpreter.
try:
    import os as _os
    if _os.environ.get("PYW7GATE") == "1":
        import pywin7gate.hook as _pyw7hook
        _pyw7hook.install()
except Exception:
    pass

# Relocation safety net, for the tree root and for the active venv.
# PyKexExe-converted Scripts shims find their interpreter relative to their own
# path, so a moved/copied environment works with zero commands.  This pass
# repairs what is left of the OLD layout (distlib shims with an absolute-path
# shebang, e.g. installed by a pip that never went through the gate): each
# environment carries a Scripts\.pyw7loc stamp naming the path it was packed at;
# when reality no longer matches it, that directory is repaired once and the
# stamp is refreshed.  A tree is repaired by rewriting shebangs to the current
# root; a venv by CONVERSION (its stub then finds the interpreter in its own
# directory, so it survives any further move).  Two independent try blocks: a
# failure in one must never take the other down with it.
def _pyw7_stamp_check(os_, scripts_dir, want):
    """None when nothing has to be done; otherwise the stamp path to rewrite
    after the repair.  First sight only records the path (pack-time state is
    trusted)."""
    stamp = os_.path.join(scripts_dir, ".pyw7loc")
    try:
        with open(stamp, "r", encoding="utf-8") as f:
            known = f.read().strip()
    except OSError:
        try:
            with open(stamp, "w", encoding="utf-8") as f:
                f.write(want)
        except OSError:
            pass
        return None
    return stamp if os_.path.normcase(known) != os_.path.normcase(want) else None


def _pyw7_stamp_write(os_, stamp, want):
    try:
        with open(stamp, "w", encoding="utf-8") as f:
            f.write(want)
    except OSError:
        pass


try:
    import contextlib as _cl
    import io as _io
    import os as _os
    import sys as _sys
    _root = _os.path.normpath(getattr(_sys, "base_prefix", _sys.prefix))
    _stamp = _pyw7_stamp_check(_os, _os.path.join(_root, "Scripts"), _root)
    if _stamp:
        from pywin7gate.__main__ import _cmd_relocate
        with _cl.redirect_stdout(_io.StringIO()):
            _rc = _cmd_relocate(_root)
        if _rc == 0:
            _pyw7_stamp_write(_os, _stamp, _root)
except Exception:
    pass

try:
    import os as _os2
    import sys as _sys2

    if _os2.name == "nt" and _os2.environ.get("PYW7ISOLATE") != "0":
        _base = _os2.path.normpath(getattr(_sys2, "base_prefix", _sys2.prefix))
        _venv = _os2.path.normpath(_sys2.prefix)
        if _venv != _base:
            _vstamp = _pyw7_stamp_check(
                _os2, _os2.path.join(_venv, "Scripts"), _venv)
            if _vstamp:
                from pywin7gate import shims as _shims2
                _stub_root = _shims2.find_stub_root(_venv)
                if _stub_root:
                    import contextlib as _cl2
                    import io as _io2
                    with _cl2.redirect_stdout(_io2.StringIO()):
                        _shims2.convert_tree(_venv, stub_root=_stub_root)
                    _pyw7_stamp_write(_os2, _vstamp, _venv)
except Exception:
    pass

# ---------------------------------------------------------------------------
# Environment isolation (hermetic tree).  A packed tree must behave as a
# self-contained environment even on machines that have their own Python or
# Anaconda installed:
#   * PATH entries that belong to a FOREIGN interpreter (a dir hosting
#     python.exe/pythonw.exe, the Scripts sibling of such a dir, anything
#     conda-flavoured) are dropped, and the tree's own root/Scripts go in
#     front.  which()/CreateProcess lookups (jupyter_core's subcommand
#     dispatch being the prime example) can then never resolve to foreign
#     shims, and foreign DLL directories stay out of the loader search path.
#   * sys.path entries that live inside a foreign installation (typically
#     injected by a host PYTHONPATH) are dropped.  This is the in-process net
#     for payload exes started directly, and it is why the launchers leave
#     PYTHONPATH/PYTHONHOME/PYTHONSTARTUP alone by default; PYW7_HERMETIC=1
#     asks them to clear that configuration before the interpreter boots.
#   * the shared per-user site (%APPDATA%\Python, common to every install of
#     the same Python version) is removed; activation-identity variables of
#     other environments (VIRTUAL_ENV, CONDA_*) are cleared so subprocesses
#     never inherit them.
# Opt out with PYW7ISOLATE=0.  Cost per start: a few dozen attribute probes.
try:
    import os as _os
    import sys as _sys

    if _os.name == "nt" and _os.environ.get("PYW7ISOLATE") != "0":
        def _pyw7_norm(p):
            return _os.path.normcase(_os.path.normpath(p))

        _exe_dir = _os.path.dirname(_sys.executable) if _sys.executable \
            else ""
        _own_roots = set()
        for _p in (getattr(_sys, "base_prefix", ""), _sys.prefix,
                   _sys.exec_prefix):
            if _p:
                _own_roots.add(_pyw7_norm(_p))
        _own = set(_own_roots)
        for _p in list(_own_roots) + ([_exe_dir] if _exe_dir else []):
            _own.add(_pyw7_norm(_os.path.join(_p, "Scripts")))
        if _exe_dir:
            _own.add(_pyw7_norm(_exe_dir))

        # %LOCALAPPDATA%\Microsoft\WindowsApps hosts Store execution-alias
        # stubs (python.exe among them); it is a general app-alias dir, not
        # an installed interpreter -- never classified as foreign.
        _la = _os.environ.get("LOCALAPPDATA", "")
        _wapps = _pyw7_norm(_os.path.join(
            _la, "Microsoft", "WindowsApps")) if _la else None

        def _pyw7_is_own(p):
            _np = _pyw7_norm(p)
            if _np in _own:
                return True
            for _r in _own_roots:
                if _np == _r or _np.startswith(_r + "\\"):
                    return True
            return False

        def _pyw7_has_python(d):
            return _os.path.isfile(_os.path.join(d, "python.exe")) or \
                _os.path.isfile(_os.path.join(d, "pythonw.exe"))

        def _pyw7_foreign_python_dir(d):
            try:
                _np = _pyw7_norm(d)
                if _pyw7_is_own(d) or (_wapps and _np == _wapps):
                    return False
                if "conda" in _np or "\\envs\\" in _np + "\\":
                    return True
                if _pyw7_has_python(d):
                    return True
                if _os.path.basename(d.rstrip("\\/")).lower() == "scripts":
                    _parent = _os.path.dirname(d.rstrip("\\/"))
                    if "conda" in _pyw7_norm(_parent) or \
                            _pyw7_has_python(_parent):
                        return True
            except Exception:
                pass
            return False

        _path = _os.environ.get("PATH", "")
        if _path:
            _kept = []
            _seen = set()
            for _d in _path.split(_os.pathsep):
                if not _d:
                    continue
                _nd = _pyw7_norm(_d)
                if _nd in _own or _nd in _seen:
                    continue
                _seen.add(_nd)
                if _pyw7_foreign_python_dir(_d):
                    continue
                _kept.append(_d)
            _front = []
            for _d in (_exe_dir,
                       _os.path.join(getattr(_sys, "base_prefix",
                                             _sys.prefix), "Scripts"),
                       getattr(_sys, "base_prefix", _sys.prefix)):
                if _d:
                    _nd = _pyw7_norm(_d)
                    if _nd not in _seen and _os.path.isdir(_d):
                        _seen.add(_nd)
                        _front.append(_d)
            _os.environ["PATH"] = _os.pathsep.join(_front + _kept)

        # sys.path scrub: drop entries that live inside a foreign install
        # (host PYTHONPATH fall-out).  The script dir and plain code dirs
        # are never touched.
        def _pyw7_foreign_syspath(p):
            try:
                if not p or _pyw7_is_own(p):
                    return False
                _np = _pyw7_norm(p)
                if _wapps and _np == _wapps:
                    return False
                if "conda" in _np or "\\envs\\" in _np + "\\":
                    return True
                _parts = _np.replace("/", "\\").split("\\")
                if _parts[-2:] == ["lib", "site-packages"]:
                    if _pyw7_has_python(_os.path.dirname(
                            _os.path.dirname(p))):
                        return True
                elif _parts[-1:] == ["lib"]:
                    if _pyw7_has_python(_os.path.dirname(p)):
                        return True
                if _pyw7_has_python(p):
                    return True
            except Exception:
                pass
            return False

        _sys.path[:] = [_p for _p in _sys.path
                        if not _pyw7_foreign_syspath(_p)]

        # the per-user site is shared with every other install of this
        # Python version on the machine -- exclude it unless explicitly
        # re-enabled with PYTHONNOUSERSITE=0
        if _os.environ.get("PYTHONNOUSERSITE") != "0":
            _os.environ.setdefault("PYTHONNOUSERSITE", "1")
            try:
                import site as _site
                _site.ENABLE_USER_SITE = False
                _us = _pyw7_norm(_site.getusersitepackages())
                _sys.path[:] = [_p for _p in _sys.path
                                if not _p or _pyw7_norm(_p) != _us]
            except Exception:
                pass

        # activation identity of OTHER environments must not leak into
        # subprocesses launched from this tree.  The caller's own
        # PYTHONPATH/PYTHONHOME/PYTHONSTARTUP are deliberately kept: the only
        # real hazard (a foreign install on the path) is already removed by
        # the PATH/sys.path scrub above.
        for _v in ("VIRTUAL_ENV", "VIRTUAL_ENV_PROMPT",
                   "CONDA_PREFIX", "CONDA_PREFIX_1", "CONDA_DEFAULT_ENV",
                   "CONDA_EXE", "CONDA_PYTHON_EXE", "CONDA_SHLVL",
                   "CONDA_BAT", "_CE_CONDA", "_CE_M"):
            _os.environ.pop(_v, None)
except Exception:
    pass
