// ============================================================================
// pykex.h -- shared CRT-free helpers for the PyKex* runtime components.
//
// PyKexLdr, PyKexExe, PyKexBoot and PyKexShim are each built as a single
// translation unit with /NODEFAULTLIB, so a header-only set of helpers is all
// the sharing that is needed: the compiler intrinsics (memset/memcpy), the
// wide/ANSI string helpers and the stderr diagnostic writer live here once
// instead of being copy-pasted into every component.
// ============================================================================
#ifndef PYKEX_H
#define PYKEX_H

#include <windows.h>

// ---- our own memset/memcpy so the compiler's intrinsics link CRT-free ------
#pragma function(memset)
#pragma function(memcpy)
void *memset(void *dst, int val, size_t n)
{
    volatile unsigned char *p = (volatile unsigned char *) dst;
    while (n--) *p++ = (unsigned char) val;
    return dst;
}
void *memcpy(void *dst, const void *src, size_t n)
{
    volatile unsigned char *d = (volatile unsigned char *) dst;
    const volatile unsigned char *s = (const volatile unsigned char *) src;
    while (n--) *d++ = *s++;
    return dst;
}

// ---- string helpers (no CRT) ------------------------------------------------
static int PykexStrLenW(const WCHAR *s)
{
    int n = 0;
    while (s[n]) n++;
    return n;
}

static void PykexStrCpyW(WCHAR *dst, const WCHAR *src)
{
    while ((*dst++ = *src++)) {}
}

static WCHAR PykexLowerW(WCHAR c)
{
    if (c >= L'A' && c <= L'Z') c += 32;
    return c;
}

static char PykexLowerA(char c)
{
    if (c >= 'A' && c <= 'Z') c += 32;
    return c;
}

static BOOL PykexStartsWithIW(const WCHAR *s, const WCHAR *prefix)
{
    while (*prefix) {
        if (PykexLowerW(*s) != PykexLowerW(*prefix)) return FALSE;
        s++; prefix++;
    }
    return TRUE;
}

static BOOL PykexEndsWithIW(const WCHAR *s, const WCHAR *suffix)
{
    int ls = PykexStrLenW(s), lf = PykexStrLenW(suffix);
    if (lf > ls) return FALSE;
    s += ls - lf;
    while (*suffix) {
        if (PykexLowerW(*s) != PykexLowerW(*suffix)) return FALSE;
        s++; suffix++;
    }
    return TRUE;
}

// case-insensitive ASCII equality
static BOOL PykexEqualsIA(const char *a, const char *b)
{
    while (*a && *b) {
        if (PykexLowerA(*a) != PykexLowerA(*b)) return FALSE;
        a++; b++;
    }
    return *a == 0 && *b == 0;
}

static BOOL PykexStartsWithIA(const char *s, const char *prefix)
{
    while (*prefix) {
        if (PykexLowerA(*s) != PykexLowerA(*prefix)) return FALSE;
        s++; prefix++;
    }
    return TRUE;
}

// case-insensitive substring search (wide)
static BOOL PykexContainsIW(const WCHAR *haystack, const WCHAR *needle)
{
    for (; *haystack; haystack++) {
        const WCHAR *h = haystack, *n = needle;
        while (*n && *h && PykexLowerW(*h) == PykexLowerW(*n)) { h++; n++; }
        if (!*n) return TRUE;
    }
    return FALSE;
}

static const WCHAR *PykexBaseNameW(const WCHAR *path)
{
    const WCHAR *base = path, *p;
    for (p = path; *p; p++)
        if (*p == L'\\' || *p == L'/') base = p + 1;
    return base;
}

// directory part of path (keeps trailing backslash); out == in is allowed
static void PykexDirNameW(WCHAR *path)
{
    int len = PykexStrLenW(path);
    while (len > 0 && path[len - 1] != L'\\' && path[len - 1] != L'/') len--;
    path[len] = 0;
}

static BOOL PykexFileExists(const WCHAR *path)
{
    return GetFileAttributesW(path) != INVALID_FILE_ATTRIBUTES;
}

// PYW7_HERMETIC=1 asks the launcher to strip the caller's PYTHONHOME /
// PYTHONPATH / PYTHONSTARTUP before the interpreter boots.  Off by default:
// those variables belong to the caller (CPython's own semantics, and the
// CPython test suite relies on them), and the machine-level contamination
// this guards against is handled by the sys.path/PATH scrub in sitecustomize.
static BOOL PykexHermeticRequested(void)
{
    WCHAR value[8];
    DWORD n = GetEnvironmentVariableW(L"PYW7_HERMETIC", value,
                                      (DWORD)(sizeof(value) / sizeof(value[0])));
    return n > 0 && n < (DWORD)(sizeof(value) / sizeof(value[0])) && value[0] == L'1';
}

// PYW7DEBUG=1 turns the launchers' diagnostics into "always print", the way
// the debug log convention already works.  Without it, a redirected stream is
// treated as noise: the test suite copies the launcher into a temp dir and
// compares stdout/stderr byte for byte (test_platform.test_architecture_via_
// symlink, test_sysconfig.test_symlink), so an informational line has to stay
// out of a pipe -- a console still shows it, because there a user is watching.
static BOOL PykexDebugEnabled(void)
{
    WCHAR value[8];
    DWORD n = GetEnvironmentVariableW(L"PYW7DEBUG", value,
                                      (DWORD)(sizeof(value) / sizeof(value[0])));
    return n > 0 && n < (DWORD)(sizeof(value) / sizeof(value[0])) && value[0] == L'1';
}

static HANDLE PykexStdErr(void)
{
    HANDLE h = GetStdHandle(STD_ERROR_HANDLE);
    if (!h || h == INVALID_HANDLE_VALUE)
        return NULL;
    return h;
}

static BOOL PykexStdErrIsConsole(void)
{
    HANDLE h = PykexStdErr();
    return h != NULL && GetFileType(h) == FILE_TYPE_CHAR;
}

// one-line diagnostic on stderr, suppressed in a redirected stream unless
// PYW7DEBUG=1 (see PykexDebugEnabled); absent in a GUI process, which is what
// the launchers want.  Fatal paths use PykexLogForce instead.
static void PykexLog(const char *msg)
{
    HANDLE h = PykexStdErr();
    if (!h || !(PykexStdErrIsConsole() || PykexDebugEnabled()))
        return;
    DWORD written;
    DWORD n = 0;
    while (msg[n]) n++;
    WriteFile(h, msg, n, &written, NULL);
}

// the same, unconditionally -- for messages that are the only explanation of
// an exit code (interpreter DLL not found, LoadLibrary failed, ...)
static void PykexLogForce(const char *msg)
{
    HANDLE h = PykexStdErr();
    if (!h)
        return;
    DWORD written;
    DWORD n = 0;
    while (msg[n]) n++;
    WriteFile(h, msg, n, &written, NULL);
}

#endif // PYKEX_H
