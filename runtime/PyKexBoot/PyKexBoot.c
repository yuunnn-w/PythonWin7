// ============================================================================
// PyKexBoot.dll -- in-process compatibility bootstrap for Win7 Python trees.
//
// Injected by PyKexLdr into the interpreter process (right after KexDll.dll),
// and from there into every descendant process, so one runtime compatibility
// layer covers the whole process tree without installing VxKex (no service,
// no IFEO, no registry, no system footprint).
//
// On attach (idempotent) it installs up to three mechanisms:
//
//   1. CPIW bypass: KexDll!KexPatchCpiwSubsystemVersionCheck() -- defeats the
//      "this application requires a newer Windows" subsystem-version check.
//
//   2. Propagation: KexDll!KexHkInstallBasicHook(ntdll!NtCreateUserProcess).
//      Every child process is created with its initial thread suspended and
//      a widened access mask, then a lazy watcher thread polls (Toolhelp,
//      <=3 s) until kernel32.dll is mapped in the child and injects
//      KexDll.dll + PyKexBoot.dll (recursing to any depth of grandchildren).
//      Immediate injection at hook time is NOT possible: kernel32 is not yet
//      mapped inside a freshly NtCreateUserProcess-ed child.  Callers that
//      asked for CREATE_SUSPENDED keep their semantics (kernel32's
//      CreateProcessInternalW balances the forced suspension on the normal
//      path).  WOW64 (32-bit) children are skipped -- this build is x64-only.
//      Two guards keep the deferred injection from racing with a child's
//      lifetime: a child that is itself an entry launcher (PyKexLdr /
//      PyKexExe / venv redirector -- the dotted python*.exe names) is not
//      scheduled, because since 0.2.0 a launcher runs the interpreter in its
//      own process and loads KexDll/PyKexBoot itself; a child that already
//      maps KexDll.dll is skipped; and a child that has begun tearing down is
//      skipped (LoadLibrary during LdrShutdownProcess ends the child with
//      0xC0000005, which the parent would report as the child's exit code).
//
//   3. Load-time import rewrite (VxKex-style): KexDll!KexHkInstallBasicHook
//      (ntdll!NtMapViewOfSection).  Every PE image mapped into the process
//      AFTER this point gets its import directory rewritten IN MEMORY before
//      the loader snaps its imports: the DLL names listed in g_Redirects
//      (kernel32, user32, advapi32, ws2_32, bcrypt, ..., api-ms-win-* sets)
//      are replaced by the corresponding VxKex extension DLL (kxbase, kxuser,
//      ...), which re-exports the host DLL's entire surface and adds the
//      Win8+ implementations.  This is the same mechanism VxKex NEXT uses
//      (KexDll.dllnotif.c / dllrewrt.c), reimplemented CRT-free on the
//      primitives KexDll exports.  Consequence: any .pyd/.dll dropped by a
//      wheel and loaded into an injected interpreter is covered WITHOUT any
//      per-file patching.  Set PYW7HOOK=0 to disable this hook (debug).
//
//      Not covered by design: images mapped before injection (the
//      interpreter core itself -- handled by the static file layer plus the
//      bootstrap IAT patch on python3xx.dll), and a child process's own
//      static imports (snapped before the watcher can inject -- such exes
//      are fixed on disk by the pywin7gate layer instead).
//
// Failure policy: every step degrades silently; worst case a process runs
// without this layer and the static file layer still applies.
//
// Diagnostics: PYW7DEBUG=1 appends low-noise lifecycle events (child-process
// creation, injection results, import rewrites) to %TEMP%\pykexboot-dbg.log.
//
// Build: CRT-free, imports kernel32 only; KexDll/ntdll functions are
// resolved at runtime with GetProcAddress.
// ============================================================================

#include <windows.h>
#include "../pykex.h"
#include <tlhelp32.h>
#include <stddef.h>

// ---- minimal NT declarations ------------------------------------------------
#ifndef THREAD_CREATE_FLAGS_CREATE_SUSPENDED
#define THREAD_CREATE_FLAGS_CREATE_SUSPENDED 0x00000001
#endif

typedef LONG NTSTATUS;
#define PYKEX_NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)

#define PYKEX_MEMORY_MAPPED_FILENAME_INFORMATION 2

typedef NTSTATUS (NTAPI *KEX_NT_CREATE_USER_PROCESS)(
    PHANDLE ProcessHandle, PHANDLE ThreadHandle,
    ACCESS_MASK ProcessDesiredAccess, ACCESS_MASK ThreadDesiredAccess,
    PVOID ProcessObjectAttributes, PVOID ThreadObjectAttributes,
    ULONG ProcessFlags, ULONG ThreadFlags,
    PVOID ProcessParameters, PVOID CreateInfo, PVOID AttributeList);

typedef NTSTATUS (NTAPI *KEX_HK_INSTALL_BASIC_HOOK)(
    PVOID ApiAddress, PVOID RedirectedAddress, PVOID HookContext);

typedef NTSTATUS (NTAPI *KEX_PATCH_CPIW)(void);

typedef NTSTATUS (NTAPI *KEX_NT_MAP_VIEW_OF_SECTION)(
    HANDLE SectionHandle, HANDLE ProcessHandle, PVOID *BaseAddress,
    ULONG ZeroBits, SIZE_T CommitSize, PLONGLONG SectionOffset,
    PSIZE_T ViewSize, DWORD InheritDisposition, DWORD AllocationType,
    DWORD MemoryProtection);

typedef NTSTATUS (NTAPI *KEX_NT_QUERY_VIRTUAL_MEMORY)(
    HANDLE ProcessHandle, PVOID BaseAddress, ULONG MemoryInformationClass,
    PVOID MemoryInformation, SIZE_T MemoryInformationLength,
    PSIZE_T ReturnLength);

// ntdll UNICODE_STRING (not exposed by windows.h)
typedef struct {
    USHORT Length;
    USHORT MaximumLength;
    WCHAR *Buffer;
} PYKEX_UNICODE_STRING;

// ---- module state -----------------------------------------------------------
static LONG      g_Initialized = 0;
static HMODULE   g_hKexDll = NULL;
static KEX_NT_CREATE_USER_PROCESS g_RealNtCreateUserProcess = NULL;
static KEX_NT_MAP_VIEW_OF_SECTION g_RealNtMapViewOfSection = NULL;
static KEX_NT_QUERY_VIRTUAL_MEMORY g_NtQueryVirtualMemory = NULL;
static WCHAR     g_PayloadDir[MAX_PATH];   // directory containing this DLL
static WCHAR     g_KexDllPath[MAX_PATH];
static WCHAR     g_BootDllPath[MAX_PATH];

// per-thread reentry guard without CRT TLS (__declspec(thread) needs CRT)
static DWORD     g_TlsIndex = TLS_OUT_OF_INDEXES;

static BOOL PykexInHook(void)
{
    return g_TlsIndex != TLS_OUT_OF_INDEXES &&
           TlsGetValue(g_TlsIndex) != NULL;
}
static void PykexSetInHook(BOOL on)
{
    if (g_TlsIndex != TLS_OUT_OF_INDEXES)
        TlsSetValue(g_TlsIndex, on ? (LPVOID) 1 : NULL);
}

// ---- debug logging (PYW7DEBUG=1 -> %TEMP%\pykexboot-dbg.log) ----------------
static LONG  g_Debug = -1;              // -1 unknown, 0 off, 1 on
static CRITICAL_SECTION g_DbgLock;
static LONG  g_DbgLockInit = 0;

static BOOL PykexDebugOn(void)
{
    WCHAR buf[8];
    if (g_Debug >= 0)
        return g_Debug != 0;
    g_Debug = (GetEnvironmentVariableW(L"PYW7DEBUG", buf, 8) > 0 &&
               buf[0] == L'1') ? 1 : 0;
    return g_Debug != 0;
}

static void PykexDbgWrite(const char *msg, int msgLen)
{
    HANDLE h;
    WCHAR path[MAX_PATH];
    DWORD n = GetTempPathW(MAX_PATH, path);
    DWORD written;
    if (!n || n >= MAX_PATH - 24)
        return;
    {
        static const WCHAR fn[] = L"pykexboot-dbg.log";
        int i = 0;
        while (fn[i]) { path[n + i] = fn[i]; i++; }
        path[n + i] = 0;
    }
    h = CreateFileW(path, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE,
                    NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE)
        return;
    WriteFile(h, msg, (DWORD) msgLen, &written, NULL);
    CloseHandle(h);
}

// append helpers into a fixed line buffer (CRT-free)
static int PykexAppendStr(char *dst, int pos, int cap, const char *s)
{
    while (*s && pos < cap - 1) dst[pos++] = *s++;
    return pos;
}
static int PykexAppendWStr(char *dst, int pos, int cap, const WCHAR *s)
{
    while (s && *s && pos < cap - 1) {
        WCHAR c = *s++;
        dst[pos++] = (c >= 32 && c < 127) ? (char) c : '?';
    }
    return pos;
}
static int PykexAppendHex(char *dst, int pos, int cap, ULONG_PTR v)
{
    char tmp[16];
    int i = 0;
    if (!v) {
        if (pos < cap - 1) dst[pos++] = '0';
        return pos;
    }
    while (v && i < 16) {
        int d = (int) (v & 0xF);
        tmp[i++] = (char) (d < 10 ? '0' + d : 'a' + d - 10);
        v >>= 4;
    }
    while (i-- > 0 && pos < cap - 1) dst[pos++] = tmp[i];
    return pos;
}

// one-line debug record: "[pid.tid] tag warg 0xnum"
static void PykexDbg(const char *tag, const WCHAR *warg, ULONG_PTR num)
{
    char line[1024];
    int pos = 0;
    if (!PykexDebugOn())
        return;
    if (InterlockedCompareExchange(&g_DbgLockInit, 1, 0) == 0)
        InitializeCriticalSection(&g_DbgLock);
    line[pos++] = '[';
    pos = PykexAppendHex(line, pos, (int) sizeof(line),
                         (ULONG_PTR) GetCurrentProcessId());
    line[pos++] = '.';
    pos = PykexAppendHex(line, pos, (int) sizeof(line),
                         (ULONG_PTR) GetCurrentThreadId());
    line[pos++] = ']';
    line[pos++] = ' ';
    pos = PykexAppendStr(line, pos, (int) sizeof(line), tag);
    if (warg) {
        line[pos++] = ' ';
        pos = PykexAppendWStr(line, pos, (int) sizeof(line), warg);
    }
    if (num) {
        line[pos++] = ' ';
        line[pos++] = '0';
        line[pos++] = 'x';
        pos = PykexAppendHex(line, pos, (int) sizeof(line), num);
    }
    line[pos++] = '\r';
    line[pos++] = '\n';
    EnterCriticalSection(&g_DbgLock);
    PykexDbgWrite(line, pos);
    LeaveCriticalSection(&g_DbgLock);
}

static void PykexDbgA(const char *tag, const char *arg, ULONG_PTR num)
{
    WCHAR w[128];
    int i = 0;
    if (!PykexDebugOn())
        return;
    while (arg && arg[i] && i < 127) {
        w[i] = (WCHAR) (unsigned char) arg[i];
        i++;
    }
    w[i] = 0;
    PykexDbg(tag, arg ? w : NULL, num);
}

// ----------------------------------------------------------------------------
// Entry-stub recognition.  In a packed tree the interpreter ENTRY points are
// PyKexLdr stubs and are the dotted names (python.exe, pythonw.exe,
// python3.14t.exe, pythonw3.14t.exe; venv redirectors keep the names
// venvlauncher*/venvwlauncher*), while the REAL interpreters are the undotted
// ones (python314.exe, pythonw314t.exe).  A stub creates its interpreter with
// CREATE_SUSPENDED and injects it before resuming it -- a clean, race-free
// injection.  A second (watcher-driven) injection of the same child is what
// races with a short-lived child's exit, so stubs are never propagated into
// and never propagate themselves.
// ----------------------------------------------------------------------------
static BOOL PykexNameIsLauncher(const WCHAR *path)
{
    const WCHAR *name = PykexBaseNameW(path);
    WCHAR stem[64];
    int i = 0, n = 0;
    BOOL dotted = FALSE;

    if (PykexStartsWithIW(name, L"pykex") ||
        PykexStartsWithIW(name, L"venvlauncher") ||
        PykexStartsWithIW(name, L"venvwlauncher"))
        return TRUE;

    if (!PykexStartsWithIW(name, L"python"))
        return FALSE;
    name += 6;
    if (PykexLowerW(*name) == L'w')
        name++;
    while (name[i] && i < 63) { stem[i] = name[i]; i++; }
    stem[i] = 0;
    // strip the extension
    n = i;
    if (n >= 4 && PykexStartsWithIW(stem + n - 4, L".exe"))
        stem[n - 4] = 0;
    else if (n)
        return FALSE;               // python* something that is not an exe
    // "python.exe" / "pythonw.exe" -> the entry stub
    if (!stem[0])
        return TRUE;
    for (i = 0; stem[i]; i++) {
        WCHAR c = stem[i];
        if (c == L'.') { dotted = TRUE; continue; }
        if (!(c >= L'0' && c <= L'9') && PykexLowerW(c) != L't')
            return FALSE;
    }
    // dotted stem (3.14t) = stub; digits only (314, 314t) = real interpreter
    return dotted;
}


// ============================================================================
// Load-time import rewrite
// ============================================================================
//
// DLL-name redirect table, distilled from VxKex NEXT's KexDll/redirects.h
// (same mapping data).  Names are matched after lowercasing, stripping a
// trailing ".dll", and -- for api-/ext- names -- stripping the 7-character
// "-lX-Y-Z" suffix.  api-ms-win-crt-* entries are deliberately omitted: the
// tree ships the real KB2999226 api-ms files, which resolve directly.
// ---------------------------------------------------------------------------
typedef struct {
    const char *From;
    const char *To;
} PYKEX_REDIRECT;

static const PYKEX_REDIRECT g_Redirects[] = {
    // Generated from pywin7gate.fixers.RUNTIME_REDIRECT_PAIRS by
    // tools/gen_redirects.py -- single source of truth is the Python list.
#include "redirects_gen.inc"
};

// Normalize an imported DLL name for table lookup: lowercase in place,
// strip a trailing ".dll", and for api-/ext- names strip the 7-char
// "-lX-Y-Z" suffix.
static void PykexNormalizeDllNameA(char *name)
{
    char *p = name;
    char *end;
    while (*p) { *p = PykexLowerA(*p); p++; }
    end = p;
    if (end - name >= 4 && end[-4] == '.' &&
        PykexLowerA(end[-3]) == 'd' && end[-2] == 'l' && end[-1] == 'l') {
        end -= 4;
        *end = 0;
    }
    if ((PykexStartsWithIA(name, "api-") || PykexStartsWithIA(name, "ext-")) &&
        end - name > 7 && end[-7] == '-') {
        end[-7] = 0;
    }
}

static const char *PykexLookupRedirect(const char *normalized)
{
    int i;
    for (i = 0; i < (int) (sizeof(g_Redirects) / sizeof(g_Redirects[0])); i++) {
        if (PykexEqualsIA(normalized, g_Redirects[i].From))
            return g_Redirects[i].To;
    }
    return NULL;
}

// Rewrite one import-directory DLL name string in place.  The replacement
// ("kxbase.dll" etc.) is never longer than the source names we accept.
static BOOL PykexRewriteNameInPlace(char *nameInImage, const char *targetNoExt)
{
    PVOID page = nameInImage;
    SIZE_T size = lstrlenA(nameInImage) + 1;
    ULONG oldProtect = 0;
    char replacement[32];
    int i = 0;
    const char *t = targetNoExt;

    while (*t && i < (int) sizeof(replacement) - 5)
        replacement[i++] = *t++;
    replacement[i++] = '.'; replacement[i++] = 'd';
    replacement[i++] = 'l'; replacement[i++] = 'l';
    replacement[i] = 0;

    if (lstrlenA(replacement) > lstrlenA(nameInImage))
        return FALSE;   // table bug guard: never overflow the original slot

    if (!VirtualProtect(page, size, PAGE_READWRITE, &oldProtect)) {
        page = (PVOID) ((ULONG_PTR) nameInImage & ~(ULONG_PTR) 0xFFF);
        size = ((ULONG_PTR) nameInImage + size) - (ULONG_PTR) page;
        if (!VirtualProtect(page, size, PAGE_READWRITE, &oldProtect))
            return FALSE;
    }
    memset(nameInImage, 0, lstrlenA(nameInImage) + 1);
    memcpy(nameInImage, replacement, lstrlenA(replacement) + 1);
    VirtualProtect(page, size, oldProtect, &oldProtect);
    return TRUE;
}

// Walk an import-style descriptor array (regular or delay) and rewrite every
// DLL name that has a redirect entry.  All offsets are validated against
// sizeOfImage so a malformed image cannot make us touch uncommitted pages
// (this build is CRT-free, so no SEH: bounds are checked explicitly).
// Returns TRUE if anything changed.
static BOOL PykexRewriteDescriptorNames(PVOID base, SIZE_T sizeOfImage,
                                        DWORD dirRva, BOOL rvaBased)
{
    BOOL changed = FALSE;
    int guard = 0;

    if (!dirRva || dirRva >= sizeOfImage)
        return FALSE;

    for (;;) {
        char *desc = (char *) base + dirRva;
        DWORD nameRva;
        char *name;
        SIZE_T maxName;
        char norm[64];
        const char *target;
        SIZE_T i;

        if (++guard > 512)          // descriptor-array runaway guard
            break;
        if (dirRva + 20 > sizeOfImage)
            break;

        nameRva = rvaBased
            ? *(DWORD *) (desc + 4)                          // ImgDelayDescr.DllNameRVA
            : ((PIMAGE_IMPORT_DESCRIPTOR) desc)->Name;
        if (!nameRva)
            break;
        if (nameRva >= sizeOfImage)
            break;
        name = (char *) base + nameRva;
        maxName = sizeOfImage - nameRva;
        if (maxName > sizeof(norm) - 1)
            maxName = sizeof(norm) - 1;

        for (i = 0; i < maxName && name[i]; i++)
            norm[i] = name[i];
        norm[i] = 0;
        if (i == maxName)
            break;                  // unterminated string: malformed image
        PykexNormalizeDllNameA(norm);

        target = PykexLookupRedirect(norm);
        if (target) {
            PykexDbgA("rewrite-name", norm, (ULONG_PTR) 0);
            PykexDbgA("rewrite-to  ", target, (ULONG_PTR) 0);
        }
        if (target && PykexRewriteNameInPlace(name, target))
            changed = TRUE;

        dirRva += (DWORD) (rvaBased ? 32 : sizeof(IMAGE_IMPORT_DESCRIPTOR));
    }
    return changed;
}

// Policy: which mapped images get their imports rewritten.
static BOOL PykexShouldRewriteImage(PVOID base, const WCHAR *devPath)
{
    const WCHAR *baseName = devPath;

    // never touch OS files (\Device\HarddiskVolumeN\Windows\...)
    if (PykexContainsIW(devPath, L"\\windows\\"))
        return FALSE;

    if (*baseName) {
        const WCHAR *p;
        for (p = devPath; *p; p++)
            if (*p == L'\\') baseName = p + 1;
    }

    // our own runtime files load correctly by construction; leave them alone
    if (PykexStartsWithIW(baseName, L"kx") ||
        PykexStartsWithIW(baseName, L"api-ms-win-") ||
        PykexStartsWithIW(baseName, L"vcruntime140") ||
        PykexStartsWithIW(baseName, L"msvcp140") ||
        PykexStartsWithIW(baseName, L"pykex") ||
        PykexStartsWithIW(baseName, L"kexdll") ||
        PykexStartsWithIW(baseName, L"ucrtbase"))
        return FALSE;

    (void) base;
    return TRUE;
}
// RTL_USER_PROCESS_PARAMETERS, x64 layout.  The SDK headers do not expose the
// type to a CRT-free build, so the fields up to ImagePathName are spelled out
// here; the static assertion below fails the build if the offsets drift.
typedef struct {
    ULONG MaximumLength;
    ULONG Length;
    ULONG Flags;
    ULONG DebugFlags;
    HANDLE ConsoleHandle;
    ULONG ConsoleFlags;
    HANDLE StandardInput;
    HANDLE StandardOutput;
    HANDLE StandardError;
    struct { PYKEX_UNICODE_STRING DosPath; HANDLE Handle; } CurrentDirectory;
    PYKEX_UNICODE_STRING DllPath;
    PYKEX_UNICODE_STRING ImagePathName;
} PYKEX_RTL_PROCESS_PARAMETERS;
typedef char PykexRuppAssert_[
    (offsetof(PYKEX_RTL_PROCESS_PARAMETERS, ImagePathName) == 0x60) ? 1 : -1];

static BOOL PykexChildIsLauncher(const void *processParameters)
{
    const PYKEX_RTL_PROCESS_PARAMETERS *pp =
        (const PYKEX_RTL_PROCESS_PARAMETERS *) processParameters;
    WCHAR buf[MAX_PATH];
    USHORT chars, i;

    if (!pp)
        return FALSE;
    chars = (USHORT) (pp->ImagePathName.Length / sizeof(WCHAR));
    if (!chars || chars >= MAX_PATH || !pp->ImagePathName.Buffer)
        return FALSE;               // no image path: stay conservative
    for (i = 0; i < chars; i++)
        buf[i] = pp->ImagePathName.Buffer[i];
    buf[chars] = 0;
    return PykexNameIsLauncher(buf);
}

static void PykexMaybeRewriteImage(PVOID base, SIZE_T viewSize)
{
    IMAGE_DOS_HEADER *dos = (IMAGE_DOS_HEADER *) base;
    IMAGE_NT_HEADERS *nt;
    IMAGE_DATA_DIRECTORY *dir;
    SIZE_T sizeOfImage;
    SIZE_T retLen = 0;
    MEMORY_BASIC_INFORMATION mbi;
    BOOL changed = FALSE;

    // no SEH in a CRT-free build: every read is bounded by the mapped
    // view size first and by the image's own SizeOfImage afterwards.
    if (viewSize < sizeof(IMAGE_DOS_HEADER))
        return;

    // Probe BEFORE the first dereference.  Non-image views (pagefile-backed
    // data sections, process-snapshot clones, guard/no-access pages) can
    // fault on read; only real image mappings (MEM_IMAGE, committed,
    // readable) are of interest anyway.
    memset(&mbi, 0, sizeof(mbi));
    if (!g_NtQueryVirtualMemory ||
        !PYKEX_NT_SUCCESS(g_NtQueryVirtualMemory(
            GetCurrentProcess(), base, 0 /* MemoryBasicInformation */,
            &mbi, sizeof(mbi), &retLen)))
        return;
    if (mbi.State != MEM_COMMIT || mbi.Type != MEM_IMAGE ||
        mbi.Protect == PAGE_NOACCESS || (mbi.Protect & PAGE_GUARD))
        return;

    if (dos->e_magic != IMAGE_DOS_SIGNATURE)
        return;
    if (dos->e_lfanew < (LONG) sizeof(IMAGE_DOS_HEADER) ||
        (SIZE_T) dos->e_lfanew + sizeof(IMAGE_NT_HEADERS) > viewSize)
        return;
    nt = (IMAGE_NT_HEADERS *) ((char *) base + dos->e_lfanew);
    if (nt->Signature != IMAGE_NT_SIGNATURE)
        return;
    if (nt->FileHeader.Machine != 0x8664)   // x64 build only rewrites x64
        return;
    sizeOfImage = nt->OptionalHeader.SizeOfImage;
    if (!sizeOfImage || sizeOfImage > viewSize)
        sizeOfImage = viewSize;

    // path-scoped policy; on query failure, skip (conservative)
    if (g_NtQueryVirtualMemory) {
        struct {
            PYKEX_UNICODE_STRING Name;
            WCHAR Buffer[1500];
        } mi;
        SIZE_T retLen = 0;
        memset(&mi, 0, sizeof(mi));
        if (!PYKEX_NT_SUCCESS(g_NtQueryVirtualMemory(
                GetCurrentProcess(), base,
                PYKEX_MEMORY_MAPPED_FILENAME_INFORMATION,
                &mi, sizeof(mi), &retLen)))
            return;
        if (PykexShouldRewriteImage(base, mi.Name.Buffer))
            PykexDbg("rewrite-scan", mi.Name.Buffer, (ULONG_PTR) base);
        else
            return;
    } else {
        return;
    }

    if (nt->OptionalHeader.NumberOfRvaAndSizes >
        IMAGE_DIRECTORY_ENTRY_IMPORT) {
        dir = &nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
        changed |= PykexRewriteDescriptorNames(base, sizeOfImage,
                                               dir->VirtualAddress, FALSE);
    }
    if (nt->OptionalHeader.NumberOfRvaAndSizes >
        IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT) {
        dir = &nt->OptionalHeader
                  .DataDirectory[IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT];
        if (dir->VirtualAddress &&
            dir->VirtualAddress + 4 <= sizeOfImage) {
            // ImgDelayDescr.Attributes bit 0 = RVAs (always set by modern linkers)
            DWORD attrs = *(DWORD *) ((char *) base + dir->VirtualAddress);
            if (attrs & 1) {
                changed |= PykexRewriteDescriptorNames(
                    base, sizeOfImage, dir->VirtualAddress, TRUE);
            }
        }
    }

    if (changed) {
        // bound-import addresses are invalid after a DLL substitution
        IMAGE_DATA_DIRECTORY *bound =
            &nt->OptionalHeader
                 .DataDirectory[IMAGE_DIRECTORY_ENTRY_BOUND_IMPORT];
        ULONG oldProtect = 0;
        PykexDbg("bound-clear", NULL, (ULONG_PTR) base);
        if (VirtualProtect(bound, sizeof(*bound), PAGE_READWRITE,
                           &oldProtect)) {
            bound->VirtualAddress = 0;
            bound->Size = 0;
            VirtualProtect(bound, sizeof(*bound), oldProtect,
                           &oldProtect);
        }
    }
}

static NTSTATUS NTAPI PykexNtMapViewOfSection(
    HANDLE SectionHandle, HANDLE ProcessHandle, PVOID *BaseAddress,
    ULONG ZeroBits, SIZE_T CommitSize, PLONGLONG SectionOffset,
    PSIZE_T ViewSize, DWORD InheritDisposition, DWORD AllocationType,
    DWORD MemoryProtection)
{
    NTSTATUS status = g_RealNtMapViewOfSection(
        SectionHandle, ProcessHandle, BaseAddress, ZeroBits, CommitSize,
        SectionOffset, ViewSize, InheritDisposition, AllocationType,
        MemoryProtection);

    if (PYKEX_NT_SUCCESS(status) &&
        ProcessHandle == GetCurrentProcess() &&   // pseudo-handle: own process
        BaseAddress && *BaseAddress &&
        ViewSize && *ViewSize >= sizeof(IMAGE_DOS_HEADER) &&
        !PykexInHook()) {
        PykexSetInHook(TRUE);
        PykexMaybeRewriteImage(*BaseAddress, *ViewSize);
        PykexSetInHook(FALSE);
    }
    return status;
}

// ============================================================================
// Propagation: pending-injection registry + watcher
// ============================================================================
#define PYKEX_MAX_PENDING 64
#define PYKEX_POLL_MS     25
#define PYKEX_DEADLINE_MS 3000

typedef struct {
    HANDLE hProcess;    // duplicated handle, watcher owns and closes it
    DWORD  Pid;
    DWORD  FirstSeen;   // GetTickCount
} PYKEX_PENDING;

static PYKEX_PENDING g_Pending[PYKEX_MAX_PENDING];
static LONG          g_PendingCount = 0;      // guarded by g_PendingLock
static CRITICAL_SECTION g_PendingLock;
static LONG          g_LockInit = 0;
static HANDLE        g_WatcherThread = NULL;

// What a pending child has already got mapped.  Both payload halves are
// tracked separately, because they can arrive separately: a PyKexLdr parent
// injects both before resuming its child (nothing to do), while a child
// started straight as python3XX.exe pulls KexDll in through its own statically
// patched core DLLs and still has no PyKexBoot -- which is the half that owns
// the load-time import rewrite.  Skipping on "KexDll is there" would leave such
// a child without the rewrite.
#define PYKEX_MOD_KERNEL32   0x1
#define PYKEX_MOD_KEXDLL     0x2
#define PYKEX_MOD_PYKEXBOOT  0x4

static DWORD PykexChildModuleState(DWORD pid)
{
    HANDLE snap;
    MODULEENTRY32W me;
    DWORD state = 0;

    PykexDbg("watcher-snap", NULL, (ULONG_PTR) pid);
    snap = CreateToolhelp32Snapshot(TH32CS_SNAPMODULE, pid);
    if (snap == INVALID_HANDLE_VALUE) {
        PykexDbg("watcher-snap-fail", NULL, (ULONG_PTR) GetLastError());
        return 0;
    }
    me.dwSize = sizeof(me);
    if (Module32FirstW(snap, &me)) {
        do {
            if (PykexStartsWithIW(PykexBaseNameW(me.szModule), L"kernel32"))
                state |= PYKEX_MOD_KERNEL32;
            else if (PykexStartsWithIW(PykexBaseNameW(me.szModule), L"pykexboot"))
                state |= PYKEX_MOD_PYKEXBOOT;
            else if (PykexStartsWithIW(PykexBaseNameW(me.szModule), L"kexdll"))
                state |= PYKEX_MOD_KEXDLL;
        } while (Module32NextW(snap, &me));
    }
    CloseHandle(snap);
    PykexDbg("watcher-snap-done", NULL, (ULONG_PTR) state);
    return state;
}

static BOOL PykexProcessAlive(HANDLE hProcess)
{
    DWORD ec = 0;
    if (!GetExitCodeProcess(hProcess, &ec))
        return FALSE;
    return ec == STILL_ACTIVE;
}

static BOOL PykexInjectRunning(HANDLE hProcess, const WCHAR *dllPath)
{
    SIZE_T bytes, size;
    LPVOID remote;
    HANDLE hThread;
    DWORD  exitCode = 0;
    LPVOID pLoadLibraryW;

    pLoadLibraryW = (LPVOID) GetProcAddress(GetModuleHandleW(L"kernel32.dll"),
                                            "LoadLibraryW");
    if (!pLoadLibraryW)
        return FALSE;

    size = (SIZE_T) (lstrlenW(dllPath) + 1) * sizeof(WCHAR);
    remote = VirtualAllocEx(hProcess, NULL, size, MEM_COMMIT | MEM_RESERVE,
                            PAGE_READWRITE);
    if (!remote)
        return FALSE;
    if (!WriteProcessMemory(hProcess, remote, dllPath, size, &bytes) ||
        bytes != size) {
        VirtualFreeEx(hProcess, remote, 0, MEM_RELEASE);
        return FALSE;
    }
    hThread = CreateRemoteThread(hProcess, NULL, 0,
                                 (LPTHREAD_START_ROUTINE) pLoadLibraryW,
                                 remote, 0, NULL);
    if (!hThread) {
        VirtualFreeEx(hProcess, remote, 0, MEM_RELEASE);
        return FALSE;
    }
    WaitForSingleObject(hThread, 5000);
    GetExitCodeThread(hThread, &exitCode);
    CloseHandle(hThread);
    VirtualFreeEx(hProcess, remote, 0, MEM_RELEASE);
    return exitCode != 0;
}

static void PykexInjectChild(HANDLE hProcess, DWORD pid, DWORD moduleState)
{
    BOOL wow64 = FALSE;
    PykexDbg("inject-child", NULL, (ULONG_PTR) pid);
    if (!PykexProcessAlive(hProcess)) {
        // The child already began tearing down: a LoadLibrary on a process in
        // LdrShutdownProcess terminates it with an access violation, which the
        // parent would then read as its exit code (0xC0000005).
        PykexDbg("inject-skip-exiting", NULL, (ULONG_PTR) pid);
        return;
    }
    if (!IsWow64Process(hProcess, &wow64) || wow64) {
        PykexDbg("inject-skip-wow64", NULL, (ULONG_PTR) pid);
        return;    // x64 DLLs cannot go into a 32-bit child
    }
    if (moduleState & PYKEX_MOD_PYKEXBOOT) {
        // Both halves are already in place (a PyKexLdr parent injects its own
        // child before resuming it) -- a second injection is pure risk.
        PykexDbg("inject-skip-present", NULL, (ULONG_PTR) pid);
        return;
    }
    if (moduleState & PYKEX_MOD_KEXDLL) {
        // KexDll got there on its own (it is imported by the statically
        // patched core DLLs of a child started as python3XX.exe directly), but
        // the half that owns the load-time import rewrite is missing.
        PykexDbg("inject-kexdll-present", NULL, (ULONG_PTR) pid);
    } else if (!PykexInjectRunning(hProcess, g_KexDllPath)) {
        PykexDbg("inject-kexdll-fail", NULL, (ULONG_PTR) pid);
        return;
    } else {
        PykexDbg("inject-kexdll-ok", NULL, (ULONG_PTR) pid);
    }
    PykexInjectRunning(hProcess, g_BootDllPath);
    PykexDbg("inject-boot-done", NULL, (ULONG_PTR) pid);
}

static DWORD WINAPI PykexWatcher(LPVOID unused)
{
    (void) unused;
    PykexDbg("watcher-enter", NULL, 0);
    for (;;) {
        int i;
        BOOL any = FALSE;
        EnterCriticalSection(&g_PendingLock);
        for (i = 0; i < PYKEX_MAX_PENDING; i++) {
            DWORD state;
            if (!g_Pending[i].hProcess)
                continue;
            any = TRUE;
            state = PykexChildModuleState(g_Pending[i].Pid);
            if (state & PYKEX_MOD_KERNEL32) {
                HANDLE h = g_Pending[i].hProcess;
                DWORD pid = g_Pending[i].Pid;
                g_Pending[i].hProcess = NULL;
                InterlockedDecrement(&g_PendingCount);
                LeaveCriticalSection(&g_PendingLock);
                PykexInjectChild(h, pid, state);
                CloseHandle(h);
                EnterCriticalSection(&g_PendingLock);
            } else if (!PykexProcessAlive(g_Pending[i].hProcess)) {
                // child gone before kernel32 was ever visible: nothing to do
                CloseHandle(g_Pending[i].hProcess);
                g_Pending[i].hProcess = NULL;
                InterlockedDecrement(&g_PendingCount);
            } else if ((DWORD) (GetTickCount() - g_Pending[i].FirstSeen)
                       > PYKEX_DEADLINE_MS) {
                CloseHandle(g_Pending[i].hProcess);
                g_Pending[i].hProcess = NULL;
                InterlockedDecrement(&g_PendingCount);
            } else {
                DWORD wr = WaitForSingleObject(g_Pending[i].hProcess, 0);
                if (wr == WAIT_OBJECT_0) {   // child exited unpropagated
                    CloseHandle(g_Pending[i].hProcess);
                    g_Pending[i].hProcess = NULL;
                    InterlockedDecrement(&g_PendingCount);
                }
            }
        }
        LeaveCriticalSection(&g_PendingLock);
        if (!any)
            break;
        Sleep(PYKEX_POLL_MS);
    }

    PykexDbg("watcher-exit", NULL, 0);
    EnterCriticalSection(&g_PendingLock);
    CloseHandle(g_WatcherThread);
    g_WatcherThread = NULL;
    LeaveCriticalSection(&g_PendingLock);
    return 0;
}

static void PykexScheduleInjection(HANDLE hProcess)
{
    int i;
    DWORD pid;

    if (!g_LockInit)
        return;
    pid = GetProcessId(hProcess);
    PykexDbg("schedule", NULL, (ULONG_PTR) pid);
    if (!pid)
        return;

    EnterCriticalSection(&g_PendingLock);
    PykexDbg("schedule-locked", NULL, (ULONG_PTR) pid);
    for (i = 0; i < PYKEX_MAX_PENDING; i++) {
        if (g_Pending[i].hProcess)
            continue;
        if (DuplicateHandle(GetCurrentProcess(), hProcess,
                            GetCurrentProcess(), &g_Pending[i].hProcess,
                            0, FALSE, DUPLICATE_SAME_ACCESS)) {
            g_Pending[i].Pid = pid;
            g_Pending[i].FirstSeen = GetTickCount();
            InterlockedIncrement(&g_PendingCount);
            if (!g_WatcherThread) {
                PykexDbg("watcher-spawn", NULL, (ULONG_PTR) pid);
                g_WatcherThread = CreateThread(NULL, 0, PykexWatcher,
                                               NULL, 0, NULL);
                PykexDbg("watcher-spawned", NULL,
                         (ULONG_PTR) g_WatcherThread);
            }
        }
        break;
    }
    LeaveCriticalSection(&g_PendingLock);
    PykexDbg("schedule-done", NULL, (ULONG_PTR) pid);
}

// ---- the NtCreateUserProcess hook -------------------------------------------
static NTSTATUS NTAPI PykexNtCreateUserProcess(
    PHANDLE ProcessHandle, PHANDLE ThreadHandle,
    ACCESS_MASK ProcessDesiredAccess, ACCESS_MASK ThreadDesiredAccess,
    PVOID ProcessObjectAttributes, PVOID ThreadObjectAttributes,
    ULONG ProcessFlags, ULONG ThreadFlags,
    PVOID ProcessParameters, PVOID CreateInfo, PVOID AttributeList)
{
    NTSTATUS status;

    if (PykexInHook() || !g_RealNtCreateUserProcess) {
        // recursion guard tripped or runtime unresolved: pass through raw
        return g_RealNtCreateUserProcess
            ? g_RealNtCreateUserProcess(ProcessHandle, ThreadHandle,
                  ProcessDesiredAccess, ThreadDesiredAccess,
                  ProcessObjectAttributes, ThreadObjectAttributes,
                  ProcessFlags, ThreadFlags, ProcessParameters,
                  CreateInfo, AttributeList)
            : 0xC0000001L /* STATUS_UNSUCCESSFUL */;
    }

    PykexSetInHook(TRUE);
    status = g_RealNtCreateUserProcess(
        ProcessHandle, ThreadHandle,
        ProcessDesiredAccess | PROCESS_VM_OPERATION | PROCESS_VM_READ |
            PROCESS_VM_WRITE | PROCESS_CREATE_THREAD |
            PROCESS_QUERY_INFORMATION,
        ThreadDesiredAccess,
        ProcessObjectAttributes, ThreadObjectAttributes,
        ProcessFlags,
        ThreadFlags | THREAD_CREATE_FLAGS_CREATE_SUSPENDED,
        ProcessParameters, CreateInfo, AttributeList);

    if (PYKEX_NT_SUCCESS(status)) {
        // A PyKexLdr stub child injects its own payload before resuming it;
        // scheduling a watcher for it would inject the same interpreter twice,
        // and the second injection can land while the child is exiting.
        if (PykexChildIsLauncher(ProcessParameters)) {
            PykexDbg("create-child-stub-skip", NULL, (ULONG_PTR) 0);
        } else {
            PykexDbg("create-child", NULL, 0);
            PykexScheduleInjection(*ProcessHandle);   // best-effort
        }
    }

    PykexSetInHook(FALSE);
    return status;
}

// ---- attach -----------------------------------------------------------------
static void PykexAttach(HINSTANCE hSelf)
{
    HMODULE hNtdll;
    WCHAR *slash;
    KEX_HK_INSTALL_BASIC_HOOK pInstallHook;
    KEX_PATCH_CPIW pPatchCpiw;
    PVOID pNtCreateUserProcess;
    PVOID pNtMapViewOfSection;
    WCHAR envBuf[8];

    if (InterlockedCompareExchange(&g_Initialized, 1, 0) != 0)
        return;

    // remember our own directory for payload paths
    if (GetModuleFileNameW(hSelf, g_PayloadDir, MAX_PATH)) {
        slash = g_PayloadDir + lstrlenW(g_PayloadDir);
        while (slash > g_PayloadDir && slash[-1] != L'\\') slash--;
        *slash = 0;
        lstrcpyW(g_KexDllPath, g_PayloadDir);
        lstrcpyW(g_KexDllPath + lstrlenW(g_KexDllPath), L"KexDll.dll");
        lstrcpyW(g_BootDllPath, g_PayloadDir);
        lstrcpyW(g_BootDllPath + lstrlenW(g_BootDllPath), L"PyKexBoot.dll");
    } else {
        return;
    }

    g_hKexDll = GetModuleHandleW(L"KexDll.dll");
    if (!g_hKexDll)
        return;    // KexDll must be injected first (PyKexLdr does)

    pPatchCpiw = (KEX_PATCH_CPIW) GetProcAddress(
        g_hKexDll, "KexPatchCpiwSubsystemVersionCheck");
    if (pPatchCpiw)
        pPatchCpiw();

    pInstallHook = (KEX_HK_INSTALL_BASIC_HOOK) GetProcAddress(
        g_hKexDll, "KexHkInstallBasicHook");
    hNtdll = GetModuleHandleW(L"ntdll.dll");

    g_RealNtCreateUserProcess = (KEX_NT_CREATE_USER_PROCESS) GetProcAddress(
        g_hKexDll, "KexNtCreateUserProcess");
    g_RealNtMapViewOfSection = (KEX_NT_MAP_VIEW_OF_SECTION) GetProcAddress(
        g_hKexDll, "KexNtMapViewOfSection");
    g_NtQueryVirtualMemory = (KEX_NT_QUERY_VIRTUAL_MEMORY) GetProcAddress(
        g_hKexDll, "KexNtQueryVirtualMemory");

    if (!pInstallHook || !hNtdll)
        return;

    g_TlsIndex = TlsAlloc();
    if (InterlockedCompareExchange(&g_LockInit, 1, 0) == 0)
        InitializeCriticalSection(&g_PendingLock);

    // 1. propagation hook.  Since 0.2.0 the entry launcher runs the interpreter
    //    in its own process (it LoadLibrary()s this DLL itself), so this
    //    process IS the interpreter and must propagate to its children.  A
    //    child that is itself a launcher stub is skipped by the hook
    //    (PykexChildIsLauncher): that child loads KexDll/PyKexBoot in-process
    //    on its own, and injecting it too would be a second, late injection.
    pNtCreateUserProcess = (PVOID) GetProcAddress(hNtdll,
                                                  "NtCreateUserProcess");
    if (g_RealNtCreateUserProcess && pNtCreateUserProcess)
        pInstallHook(pNtCreateUserProcess, PykexNtCreateUserProcess, NULL);

    // 2. load-time import-rewrite hook (PYW7HOOK=0 disables it)
    envBuf[0] = 0;
    if (GetEnvironmentVariableW(L"PYW7HOOK", envBuf, 8) == 0 ||
        envBuf[0] != L'0') {
        pNtMapViewOfSection = (PVOID) GetProcAddress(hNtdll,
                                                     "NtMapViewOfSection");
        if (g_RealNtMapViewOfSection && g_NtQueryVirtualMemory &&
            pNtMapViewOfSection)
            pInstallHook(pNtMapViewOfSection, PykexNtMapViewOfSection, NULL);
    }
}

BOOL WINAPI DllMain(HINSTANCE hinst, DWORD reason, LPVOID reserved)
{
    (void) reserved;
    if (reason == DLL_PROCESS_ATTACH)
        PykexAttach(hinst);
    return TRUE;
}
