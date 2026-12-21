// ============================================================================
// PyKexLdr.c -- bootstrap launcher for Win7-compatible Python trees.
//
// This executable takes the place of the original entry-point exes
// (python.exe / pythonw.exe / pythonX.Yt.exe / pythonwX.Yt.exe, which the
// packaging step renamed to python3XX.exe / pythonw3XX.exe / ...).  Since
// 0.2.0 it runs the interpreter IN ITS OWN PROCESS (it used to start the real
// python3XX.exe suspended, inject into it and wait):
//
//   1. Resolves the interpreter DLL next to itself: scan for python3*.dll
//      (excluding the python3.dll stable-ABI shim), derive the version stem
//      ("39", "312", "315t"), dll = "python" + stem + ".dll".
//      If none is next to us (this launcher is a copy inside a venv's Scripts,
//      e.g. the 3.13+ venv redirector replaced by build_pack, or a <=3.12 venv
//      that copied the launcher): read ..\pyvenv.cfg, take its "home" directory
//      and resolve the DLL there.
//   2. Scrubs the environment (hermetic-tree policy, see below).
//   3. LoadLibrary(KexDll.dll), LoadLibrary(PyKexBoot.dll) -- both from the
//      directory the interpreter DLL lives in.  KexDll provides the VxKex
//      primitives (inline hook engine, direct-syscall wrappers, CPIW bypass);
//      PyKexBoot installs the NtMapViewOfSection import-rewrite hook and the
//      NtCreateUserProcess child-propagation hook.
//   4. LoadLibrary(python3XX.dll) -- its imports are rewritten in memory by
//      the hook installed in step 3, and it is the same DLL the original
//      python3XX.exe imports.
//   5. Calls the DLL's exported Py_Main(argc, argv) (that is literally all the
//      original python3XX.exe does) and exits with its return code.
//
// Why in-process: the old design had one extra process between the user and
// the interpreter (stub -> python3XX.exe, injected from outside).  That cost a
// CreateProcess + three remote-injection round trips per start, and it made
// the process that multiprocessing thinks it created (the stub) a different
// process from the one that runs the code -- pool worker handles could not be
// duplicated across that extra level.  Now the process that was created IS
// the interpreter: no remote injection at all (nothing for AV/EDR to watch
// beyond a LoadLibrary in our own process), and sys.executable is the launcher
// path as before.
//
// Command line handling: GetCommandLineW() is parsed with CommandLineToArgvW
// (loaded from shell32 at run time so the static import table stays
// kernel32-only) and handed to Py_Main as wchar_t**; argv[0] is the path the
// user typed, which is what getpath.py uses for sys.executable and venv
// detection.
//
// Hermetic-tree policy (opt-in, PYW7_HERMETIC=1): before the interpreter
// starts, the launcher strips PYTHONHOME/PYTHONPATH/PYTHONSTARTUP from its
// environment and sets PYTHONNOUSERSITE=1, so a host-level Python/Anaconda
// configuration cannot hijack the payload's stdlib or site-packages
// resolution.  Off by default, so the caller's own Python configuration is
// honored.  The always-on half is in-process: the tree's sitecustomize.py
// scrubs foreign interpreter directories out of PATH and foreign installation
// paths out of sys.path.
//
// Failure policy: if KexDll/PyKexBoot are missing the interpreter still runs
// (the static file layer does not depend on the runtime layer); only a missing
// interpreter DLL or a missing Py_Main export is fatal (exit 9009).
//
// Build: CRT-free (build.bat: /NODEFAULTLIB /ENTRY), imports kernel32 only.
// Two variants from this one source file:
//   console  (default)         -> python.exe,  pythonX.Yt.exe
//   GUI      (/DPYW7_GUI)      -> pythonw.exe, pythonwX.Yt.exe
// ============================================================================

#include <windows.h>
#include "../pykex.h"

// ----------------------------------------------------------------------------
// version-stem discovery: scan a directory for python3*.dll
//   python39.dll   -> stem "39"   (regular)
//   python314.dll  -> stem "314"  (regular)
//   python314t.dll -> stem "314t" (free-threaded)
//   python3.dll    -> skipped (stable-ABI shim)
// wantT selects the free-threaded stem when available.
// Returns TRUE and fills outStem (e.g. L"314") on success.
// ----------------------------------------------------------------------------
static BOOL PykexFindVersionStem(const WCHAR *dir, BOOL wantT,
                                 WCHAR *outStem, DWORD outCch)
{
    WCHAR pattern[MAX_PATH];
    WIN32_FIND_DATAW fd;
    HANDLE h;
    WCHAR stemNonT[16];
    WCHAR stemT[16];
    int i;

    stemNonT[0] = 0;
    stemT[0] = 0;

    PykexStrCpyW(pattern, dir);
    PykexStrCpyW(pattern + PykexStrLenW(pattern), L"python3*.dll");
    h = FindFirstFileW(pattern, &fd);
    if (h == INVALID_HANDLE_VALUE)
        return FALSE;
    do {
        const WCHAR *name = fd.cFileName;
        WCHAR stem[16];
        int len, slen;
        BOOL isT;
        BOOL hasDigit;

        if (!PykexStartsWithIW(name, L"python3") ||
            !PykexEndsWithIW(name, L".dll"))
            continue;
        len = PykexStrLenW(name);
        // stem = middle part between "python" and ".dll", e.g. "314t"
        slen = len - 6 - 4;
        if (slen < 2 || slen > 8)
            continue;
        for (i = 0; i < slen; i++)
            stem[i] = name[6 + i];
        stem[slen] = 0;
        if (PykexLowerW(stem[0]) != L'3')
            continue;
        // remainder after the leading '3' must be digits with an optional
        // trailing t, and must contain at least one digit -- this rejects
        // the stable-ABI shims python3.dll ("3") and python3t.dll ("3t")
        hasDigit = FALSE;
        for (i = 1; i < slen; i++) {
            WCHAR c = PykexLowerW(stem[i]);
            if (c >= L'0' && c <= L'9') {
                hasDigit = TRUE;
                continue;
            }
            if (!(c == L't' && i == slen - 1))
                break;
        }
        if (i < slen || !hasDigit)
            continue;
        isT = (PykexLowerW(stem[slen - 1]) == L't');
        if (isT) {
            if (!stemT[0]) PykexStrCpyW(stemT, stem);
        } else {
            if (!stemNonT[0]) PykexStrCpyW(stemNonT, stem);
        }
    } while (FindNextFileW(h, &fd));
    FindClose(h);

    {
        const WCHAR *pick = NULL;
        if (wantT && stemT[0])
            pick = stemT;
        else if (stemNonT[0])
            pick = stemNonT;
        else if (stemT[0])
            pick = stemT;
        if (!pick)
            return FALSE;
        if ((DWORD) (PykexStrLenW(pick) + 1) > outCch)
            return FALSE;
        PykexStrCpyW(outStem, pick);
    }
    return TRUE;
}

// parse "home = <dir>" out of a pyvenv.cfg file; returns TRUE on success.
// venv writes pyvenv.cfg as UTF-8; decode the home value as UTF-8 first and
// fall back to the ANSI codepage (naive byte-widening breaks non-ASCII
// install paths).
static BOOL PykexReadVenvHome(const WCHAR *cfgPath, WCHAR *outHome,
                              DWORD outCch)
{
    HANDLE h;
    char buf[2048];
    DWORD got = 0, i;
    BOOL ok = FALSE;

    h = CreateFileW(cfgPath, GENERIC_READ, FILE_SHARE_READ, NULL,
                    OPEN_EXISTING, 0, NULL);
    if (h == INVALID_HANDLE_VALUE)
        return FALSE;
    if (!ReadFile(h, buf, sizeof(buf) - 1, &got, NULL))
        got = 0;
    CloseHandle(h);
    buf[got] = 0;

    for (i = 0; i < got && !ok; i++) {
        // line start: match "home" case-insensitively
        if ((i == 0 || buf[i - 1] == '\n') &&
            (buf[i] == 'h' || buf[i] == 'H') &&
            (buf[i + 1] == 'o' || buf[i + 1] == 'O') &&
            (buf[i + 2] == 'm' || buf[i + 2] == 'M') &&
            (buf[i + 3] == 'e' || buf[i + 3] == 'E')) {
            DWORD j = i + 4;
            char line[1024];
            DWORD k = 0, len;
            int n;
            while (buf[j] == ' ' || buf[j] == '=') j++;
            while (buf[j] && buf[j] != '\r' && buf[j] != '\n' &&
                   k + 1 < sizeof(line))
                line[k++] = buf[j++];
            while (k > 0 && line[k - 1] == ' ') k--;   // rtrim
            if (!k)
                continue;
            n = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS,
                                    line, (int) k, outHome, (int) outCch - 1);
            if (n <= 0)
                n = MultiByteToWideChar(CP_ACP, 0, line, (int) k,
                                        outHome, (int) outCch - 1);
            if (n <= 0)
                return FALSE;
            outHome[n] = 0;
            len = (DWORD) n;
            ok = len > 0;
        }
    }
    if (ok && outHome[PykexStrLenW(outHome) - 1] != L'\\')
        PykexStrCpyW(outHome + PykexStrLenW(outHome), L"\\");
    return ok;
}

// build "<dir>python<stem>.dll"
static void PykexBuildDllName(const WCHAR *dir, const WCHAR *stem,
                              WCHAR *out, DWORD outCch)
{
    WCHAR tmp[MAX_PATH];
    PykexStrCpyW(tmp, dir);
    PykexStrCpyW(tmp + PykexStrLenW(tmp), L"python");
    PykexStrCpyW(tmp + PykexStrLenW(tmp), stem);
    PykexStrCpyW(tmp + PykexStrLenW(tmp), L".dll");
    if ((DWORD) (PykexStrLenW(tmp) + 1) <= outCch)
        PykexStrCpyW(out, tmp);
    else
        out[0] = 0;
}

// Resolve the interpreter DLL.  Fills dllPath and payloadDir (the directory
// the interpreter DLL and the Kex payload live in).  Sets *inVenv when the
// venv fallback was used.
static BOOL PykexResolveDll(const WCHAR *selfPath, BOOL wantT,
                            WCHAR *dllPath, DWORD dllCch,
                            WCHAR *payloadDir, DWORD payloadDirCch,
                            BOOL *inVenv)
{
    WCHAR dir[MAX_PATH];
    WCHAR stem[16];

    *inVenv = FALSE;
    PykexStrCpyW(dir, selfPath);
    PykexDirNameW(dir);

    if (PykexFindVersionStem(dir, wantT, stem, 16)) {
        PykexBuildDllName(dir, stem, dllPath, dllCch);
        if (dllPath[0] && PykexFileExists(dllPath)) {
            PykexStrCpyW(payloadDir, dir);
            return TRUE;
        }
    }

    // venv fallback: we are a copied launcher inside venv\Scripts
    {
        WCHAR parent[MAX_PATH];
        WCHAR cfg[MAX_PATH];
        WCHAR home[MAX_PATH];
        int len;

        PykexStrCpyW(parent, dir);
        len = PykexStrLenW(parent);
        if (len > 0) parent[len - 1] = 0;      // strip trailing backslash
        PykexDirNameW(parent);                  // one level up = venv root
        PykexStrCpyW(cfg, parent);
        PykexStrCpyW(cfg + PykexStrLenW(cfg), L"pyvenv.cfg");
        if (PykexFileExists(cfg) &&
            PykexReadVenvHome(cfg, home, MAX_PATH) &&
            PykexFindVersionStem(home, wantT, stem, 16)) {
            PykexBuildDllName(home, stem, dllPath, dllCch);
            if (dllPath[0] && PykexFileExists(dllPath)) {
                PykexStrCpyW(payloadDir, home);
                *inVenv = TRUE;
                return TRUE;
            }
        }
    }

    dllPath[0] = 0;
    return FALSE;
}

typedef int (WINAPI *PYKEX_PY_MAIN)(int argc, wchar_t **argv);

// ----------------------------------------------------------------------------
// main logic
// ----------------------------------------------------------------------------
static DWORD PykexMain(void)
{
    WCHAR selfPath[MAX_PATH];
    WCHAR dllPath[MAX_PATH];
    WCHAR payloadDir[MAX_PATH];
    WCHAR kexDll[MAX_PATH];
    WCHAR bootDll[MAX_PATH];
    BOOL inVenv = FALSE;
    BOOL wantT = FALSE;
    HMODULE hKex = NULL, hBoot = NULL, hPy = NULL;
    PYKEX_PY_MAIN pyMain = NULL;
    int argc = 0;
    wchar_t **argv = NULL;
    int rc = 1;

    GetModuleFileNameW(NULL, selfPath, MAX_PATH);

    // flavor from our own file name: a trailing 't' before .exe selects the
    // free-threaded variant (python3.14t.exe)
    wantT = PykexEndsWithIW(PykexBaseNameW(selfPath), L"t.exe");

    if (!PykexResolveDll(selfPath, wantT,
                         dllPath, MAX_PATH,
                         payloadDir, MAX_PATH, &inVenv)) {
        PykexLogForce("PyKexLdr: interpreter DLL not found "
                 "(looked next to launcher, then ..\\pyvenv.cfg home)\r\n");
        return 9009;
    }

    // Hermetic-tree policy, boot-time half -- opt-in with PYW7_HERMETIC=1.
    // A host-level PYTHONHOME/PYTHONPATH (another Python or an Anaconda
    // install) would hijack the payload's stdlib and site-packages resolution
    // BEFORE any Python-side guard could run.  By default these variables are
    // left alone: they belong to the caller, and the contamination they used
    // to cause is handled in-process by sitecustomize's foreign-sys.path
    // scrub.  PYTHONNOUSERSITE is sitecustomize's business too; it is only
    // forced here in hermetic mode.
    if (PykexHermeticRequested()) {
        SetEnvironmentVariableW(L"PYTHONHOME", NULL);
        SetEnvironmentVariableW(L"PYTHONPATH", NULL);
        SetEnvironmentVariableW(L"PYTHONSTARTUP", NULL);
        SetEnvironmentVariableW(L"PYTHONNOUSERSITE", L"1");
    }

    // payload paths live next to the interpreter DLL
    PykexStrCpyW(kexDll, payloadDir);
    PykexStrCpyW(kexDll + PykexStrLenW(kexDll), L"KexDll.dll");
    PykexStrCpyW(bootDll, payloadDir);
    PykexStrCpyW(bootDll + PykexStrLenW(bootDll), L"PyKexBoot.dll");

    // Best effort: the statically patched tree runs without the runtime
    // layer.  LOAD_WITH_ALTERED_SEARCH_PATH makes the payload DLLs resolve
    // their own siblings (KexDll imports from its own directory, the
    // interpreter DLL's kx*/api-ms* imports from the payload directory) even
    // when the launcher itself lives in a venv's Scripts.
    if (PykexFileExists(kexDll))
        hKex = LoadLibraryExW(kexDll, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
    if (PykexFileExists(bootDll))
        hBoot = LoadLibraryExW(bootDll, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
    if (!hKex || !hBoot)
        PykexLog("PyKexLdr: runtime layer not loaded; "
                 "continuing without it\r\n");

    hPy = LoadLibraryExW(dllPath, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
    if (!hPy) {
        PykexLogForce("PyKexLdr: LoadLibrary of the interpreter DLL failed\r\n");
        return 9009;
    }
    pyMain = (PYKEX_PY_MAIN) GetProcAddress(hPy, "Py_Main");
    if (!pyMain) {
        PykexLogForce("PyKexLdr: interpreter DLL has no Py_Main export\r\n");
        return 9009;
    }

    // The original python3XX.exe does nothing but call Py_Main(argc, argv)
    // with the CRT-parsed command line; CommandLineToArgvW is the same
    // parsing the shell and Python's own subprocess use.  shell32 is loaded
    // dynamically so the static import table stays kernel32-only.
    {
        HMODULE hShell = LoadLibraryW(L"shell32.dll");
        typedef LPWSTR * (WINAPI *PYKEX_CMDLINE_TO_ARGV)(LPCWSTR, int *);
        PYKEX_CMDLINE_TO_ARGV toArgv = NULL;
        if (hShell)
            toArgv = (PYKEX_CMDLINE_TO_ARGV) GetProcAddress(hShell,
                                                            "CommandLineToArgvW");
        if (!toArgv) {
            PykexLogForce("PyKexLdr: CommandLineToArgvW unavailable\r\n");
            return 9009;
        }
        argv = toArgv(GetCommandLineW(), &argc);
        if (!argv) {
            PykexLogForce("PyKexLdr: CommandLineToArgvW failed\r\n");
            return 9009;
        }
    }

    rc = pyMain(argc, argv);
    return (DWORD) rc;
}

// ----------------------------------------------------------------------------
// CRT-free entry points
// ----------------------------------------------------------------------------
#ifdef PYW7_GUI
void WINAPI PykexEntryPoint(void)
#else
void PykexEntryPoint(void)
#endif
{
    ExitProcess(PykexMain());
}
