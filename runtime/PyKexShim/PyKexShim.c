// ============================================================================
// PyKexShim.dll -- the functions this package implements itself, for the two
// reasons a Win8+ API is either missing on Windows 7 or present there as a
// stub:
//
//   AddDllDirectory / RemoveDllDirectory  -- Win8+, KxBase has no real
//          implementation, so the fallback route (no PyKexBoot) uses this
//          module: AddDllDirectory appends the directory to PATH (the standard
//          LoadLibrary search then finds it) and returns a non-NULL simulated
//          cookie; RemoveDllDirectory validates the cookie and returns TRUE,
//          leaving PATH entries in place (documented limitation).
//   PssCaptureSnapshot / PssQuerySnapshot / PssFreeSnapshot -- Win8.1+, KxBase's
//          versions return ERROR_NOT_SUPPORTED, which surfaced as
//          os.getppid() -> [WinError 50].  Implemented with
//          NtQueryInformationProcess (see below).
//   GetCurrentThreadStackLimits -- Win8+, KxBase's TEB-based pair does not
//          contain the live stack pointer on Windows 7, which broke CPython's
//          recursion-limit arithmetic (W7-02).  Implemented from the calling
//          thread's own TEB (see below).
//
// The packaging step (build_pack.py) points the import descriptors at this DLL
// where these functions are involved (fixers.OWN_IMPL_FUNCS, ahead of the
// KxBase targets).  CRT-free, imports kernel32 only.
// ============================================================================

#include <windows.h>
#include <intrin.h>          // __readgsqword / __readfsdword

// We deliberately provide these kernel32-looking exports ourselves.
#pragma warning(disable: 4273)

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

#define PYKEX_PATH_MAX 32000

static LONG  g_Cookie = 0;
static LONG  g_LockInit = 0;
static CRITICAL_SECTION g_PathLock;

static BOOL PykexPathContains(const WCHAR *path, const WCHAR *dir)
{
    // case-insensitive component-wise search for dir in ';'-separated path
    int dlen = lstrlenW(dir);
    const WCHAR *p = path;
    while (*p) {
        const WCHAR *end = p;
        while (*end && *end != L';') end++;
        if ((int) (end - p) == dlen) {
            int i;
            for (i = 0; i < dlen; i++) {
                WCHAR a = p[i], b = dir[i];
                if (a >= L'A' && a <= L'Z') a += 32;
                if (b >= L'A' && b <= L'Z') b += 32;
                if (a != b) break;
            }
            if (i == dlen)
                return TRUE;
        }
        p = *end ? end + 1 : end;
    }
    return FALSE;
}

__declspec(dllexport) PVOID WINAPI AddDllDirectory(PCWSTR NewDirectory)
{
    static WCHAR path[PYKEX_PATH_MAX];
    DWORD got;
    int plen, dlen;

    if (!NewDirectory || !NewDirectory[0])
        return NULL;
    if (!g_LockInit) {
        if (InterlockedCompareExchange(&g_LockInit, 1, 0) == 0)
            InitializeCriticalSection(&g_PathLock);
    }

    EnterCriticalSection(&g_PathLock);
    got = GetEnvironmentVariableW(L"PATH", path, PYKEX_PATH_MAX);
    if (got >= PYKEX_PATH_MAX) {
        LeaveCriticalSection(&g_PathLock);
        return NULL;
    }
    if (got == 0)
        path[0] = 0;

    if (!PykexPathContains(path, NewDirectory)) {
        plen = lstrlenW(path);
        dlen = lstrlenW(NewDirectory);
        if (plen + dlen + 2 >= PYKEX_PATH_MAX) {
            LeaveCriticalSection(&g_PathLock);
            return NULL;
        }
        if (plen > 0 && path[plen - 1] != L';')
            path[plen++] = L';';
        memcpy(path + plen, NewDirectory, (SIZE_T) (dlen + 1) * sizeof(WCHAR));
        SetEnvironmentVariableW(L"PATH", path);
    }
    LeaveCriticalSection(&g_PathLock);

    // non-NULL simulated cookie, monotonically increasing
    return (PVOID) (ULONG_PTR) InterlockedIncrement(&g_Cookie);
}

__declspec(dllexport) BOOL WINAPI RemoveDllDirectory(PVOID Cookie)
{
    if (!Cookie)
        return FALSE;
    return TRUE;   // PATH entries intentionally left in place (fallback)
}

// ---------------------------------------------------------------------------
// Process Snapshots API (Windows 8.1+): PssCaptureSnapshot / PssQuerySnapshot
// / PssFreeSnapshot.  CPython 3.12's os.getppid() on Windows calls them via
// api-ms-win-core-processsnapshot; on Windows 7 that import is retargeted to
// KxBase, whose versions are stubs returning ERROR_NOT_SUPPORTED -- which is
// what shows up as OSError [WinError 50] from os.getppid().  CPython only asks
// PSS_QUERY_PROCESS_INFORMATION for ParentProcessId (PSS_PROCESS_INFORMATION
// shares its first six fields with PROCESS_BASIC_INFORMATION, so one
// NtQueryInformationProcess fills UniqueProcessId / ParentProcessId in place).
// CPython 3.15 uses NtQueryInformationProcess directly and never gets here.
// ---------------------------------------------------------------------------

/* Exactly PROCESS_BASIC_INFORMATION (48 bytes on x64) -- NtQueryInformationProcess
   rejects any other length for ProcessBasicInformation with
   STATUS_INFO_LENGTH_MISMATCH.  PSS_PROCESS_INFORMATION starts with the same six
   fields, so the kernel fills the PSS layout's UniqueProcessId / ParentProcessId
   in place. */
typedef struct {
    LONG ExitStatus;                /* 0x00 */
    PVOID PebBaseAddress;           /* 0x08 */
    ULONG_PTR AffinityMask;         /* 0x10 */
    LONG BasePriority;              /* 0x18 */
    ULONG_PTR UniqueProcessId;      /* 0x20 */
    ULONG_PTR ParentProcessId;      /* 0x28 */
} PYKEX_PSS_LIKE_PBI;

typedef struct {
    HANDLE Process;
} PYKEX_PSS_SNAPSHOT;

__declspec(dllexport) ULONG WINAPI PssCaptureSnapshot(
    HANDLE ProcessHandle, DWORD CaptureFlags, DWORD ThreadContextFlags,
    void **SnapshotHandle)
{
    PYKEX_PSS_SNAPSHOT *snap;
    (void) CaptureFlags;
    (void) ThreadContextFlags;
    if (!SnapshotHandle)
        return ERROR_INVALID_PARAMETER;
    snap = (PYKEX_PSS_SNAPSHOT *) HeapAlloc(GetProcessHeap(), 0, sizeof(*snap));
    if (!snap)
        return ERROR_NOT_ENOUGH_MEMORY;
    snap->Process = ProcessHandle;
    *SnapshotHandle = (void *) snap;
    return ERROR_SUCCESS;
}

__declspec(dllexport) ULONG WINAPI PssQuerySnapshot(
    void *SnapshotHandle, ULONG InformationClass, PVOID Buffer,
    ULONG BufferLength)
{
    typedef LONG (WINAPI *PFN_NQIP)(HANDLE, ULONG, PVOID, ULONG, PULONG);
    PFN_NQIP query;
    HMODULE ntdll;
    PYKEX_PSS_LIKE_PBI local;
    PYKEX_PSS_LIKE_PBI *out;
    LONG status;
    UCHAR *b;
    unsigned i;

    (void) SnapshotHandle;
    if (InformationClass != 0 /* PSS_QUERY_PROCESS_INFORMATION */)
        return ERROR_NOT_SUPPORTED;
    if (!Buffer || BufferLength < sizeof(PYKEX_PSS_LIKE_PBI) ||
        BufferLength > 65536)
        return ERROR_INVALID_PARAMETER;

    ntdll = GetModuleHandleW(L"ntdll.dll");
    if (!ntdll)
        return ERROR_NOT_SUPPORTED;
    query = (PFN_NQIP) GetProcAddress(ntdll, "NtQueryInformationProcess");
    if (!query)
        return ERROR_NOT_SUPPORTED;

    for (i = 0, b = (UCHAR *) &local; i < sizeof(local); i++)
        b[i] = 0;
    status = query(GetCurrentProcess(), 0 /* ProcessBasicInformation */,
                   &local, sizeof(local), NULL);
    if (status < 0)
        return ERROR_NOT_SUPPORTED;

    for (i = 0, b = (UCHAR *) Buffer; i < BufferLength; i++)
        b[i] = 0;
    /* PSS_PROCESS_INFORMATION as declared in um/processsnapshot.h (x64, natural
       alignment): ExitStatus 0, PebBaseAddress 8, AffinityMask 16,
       BasePriority 24, ProcessId (DWORD) 28, ParentProcessId (DWORD) 32,
       Flags 36.  Note they are DWORDs, not ULONG_PTRs. */
    *(DWORD *) ((UCHAR *) Buffer + 28) = (DWORD) GetProcessId(GetCurrentProcess());
    *(DWORD *) ((UCHAR *) Buffer + 32) = (DWORD) local.ParentProcessId;
    *(DWORD *) ((UCHAR *) Buffer + 36) = 0;
    (void) out;
    return ERROR_SUCCESS;
}

__declspec(dllexport) ULONG WINAPI PssFreeSnapshot(
    HANDLE ProcessHandle, void *SnapshotHandle)
{
    (void) ProcessHandle;
    if (SnapshotHandle)
        HeapFree(GetProcessHeap(), 0, SnapshotHandle);
    return ERROR_SUCCESS;
}

// ---------------------------------------------------------------------------
// GetCurrentThreadStackLimits (Windows 8+).
//
// KxBase implements it as TEB DeallocationStack..StackBase, and on a Windows 7
// session the numbers that comes back (measured on the real machine:
// low 0x160000, high 0x440000) does NOT contain the running thread's stack
// pointer (0x1849998).  CPython's hardware_stack_limits() feeds that pair into
// the recursion-limit arithmetic and its assertions abort -- acceptance report
// W7-02 (`_testinternalcapi.test_threadstate_set_stack_protection`, and
// `test_capi` in the same file).  Here we read the calling thread's own TEB and
// report the committed range, which by construction brackets the current
// stack pointer; the top and the base of the *initial* stack are the same two
// fields on every Windows version, so this needs no Win8 API.
// ---------------------------------------------------------------------------

typedef struct {
    void *ExceptionList;          /* 0x00 */
    void *StackBase;              /* 0x08 */
    void *StackLimit;             /* 0x10 */
    void *SubSystemTib;           /* 0x18 */
    void *FiberData;              /* 0x20 */
    void *ArbitraryUserPointer;   /* 0x28 */
    void *Self;                   /* 0x30 */
} PYKEX_TIB;

static PYKEX_TIB *pykex_teb(void)
{
    uintptr_t teb;
#if defined(_M_X64)
    // NtCurrentTeb(): the TEB pointer is the value *at* NT_TIB.Self (0x30 on
    // x64).  __readgsqword(0) would be the ExceptionList -- usually NULL, and
    // then every field below it is a NULL dereference.
    teb = (uintptr_t) __readgsqword(0x30);
#else
    // x86: NT_TIB.Self is at 0x1C (seven 4-byte pointers)
    teb = (uintptr_t) __readfsdword(0x1C);
#endif
    return (PYKEX_TIB *) teb;
}

/* What the real GetCurrentThreadStackLimits reports as the low limit is
   StackBase minus the process's stack reservation, rounded up to pages
   (measured against kernel32 on Windows 11: StackBase 0x...ECE0000,
   reservation 3,000,000 bytes -> 0x...2E0000 rounded -> low 0x...A00000,
   exactly what kernel32 returned).  TEB fields are not enough: StackLimit is
   only the committed edge (measured 40 KB below the top), so CPython would see
   a 40 KB stack and trip "unrecoverable stack overflow" immediately. */
static ULONG_PTR pykex_stack_reserve(void)
{
    HMODULE exe = GetModuleHandleW(NULL);
    const unsigned char *d;
    unsigned long pe_off, opt;
    unsigned short magic;
    unsigned long long reserve = 0;

    if (!exe)
        return 0;
    d = (const unsigned char *) exe;
    /* byte-wise: an unsigned short read of "MZ" is 0x5A4D, while the char
       constant 'MZ' is 0x4D5A -- comparing them is silently always false. */
    if (d[0] != 'M' || d[1] != 'Z')
        return 0;
    pe_off = *(const unsigned long *) (d + 0x3C);   /* e_lfanew, a DWORD */
    if (d[pe_off] != 'P' || d[pe_off + 1] != 'E')
        return 0;
    opt = pe_off + 24;
    magic = *(const unsigned short *) (d + opt);
    /* IMAGE_OPTIONAL_HEADER.SizeOfStackReserve: 8 bytes at opt+72 for PE32+,
       4 bytes at opt+72 for PE32 (the layout is identical up to that point). */
    if (magic == 0x20B) {
        reserve = *(const unsigned long long *) (d + opt + 72);
    } else if (magic == 0x10B) {
        reserve = *(const unsigned long *) (d + opt + 72);
    }
    /* round up to pages, the way the loader rounds the reservation */
    return (ULONG_PTR) ((reserve + 4095ull) & ~(ULONG_PTR) 4095);
}

__declspec(dllexport) VOID WINAPI GetCurrentThreadStackLimits(
    ULONG_PTR *LowLimit, ULONG_PTR *HighLimit)
{
    PYKEX_TIB *teb = pykex_teb();
    unsigned char here;
    ULONG_PTR sp = (ULONG_PTR) (uintptr_t) &here;
    ULONG_PTR high = 0, low = 0;
    ULONG_PTR reserve;

    if (teb)
        high = (ULONG_PTR) teb->StackBase;
    reserve = pykex_stack_reserve();
    if (high && reserve)
        low = high - reserve;
    if (high && !low)
        low = (ULONG_PTR) teb->StackLimit;
    if (sp < low)
        low = sp;            /* never report a range that excludes the stack */
    if (LowLimit) *LowLimit = low;
    if (HighLimit) *HighLimit = high;
}



/* temporary: report what the implementation sees, including the stack pointer
   taken from a local (the caller's own frame). */
/* InterlockedIncrement / InterlockedDecrement: kernel32 exports them from
   Windows 8 on (the Win7 baseline has neither), while vendored CRT copies
   (msvcp140 and friends) import them by name -- so the loader fails with
   ERROR_PROC_NOT_FOUND before any hook is involved.  Same semantics as the
   intrinsic (return the value *after* the update), built on
   InterlockedCompareExchange, which Windows 7 does have. */
static LONG pykex_interlocked(LONG *Addres, LONG Delta)
{
    LONG value;
    do {
        value = *Addres;
    } while (InterlockedCompareExchange(Addres, value + Delta, value) != value);
    return value + Delta;
}

/* the export names have to be the ones the victim imports, but MSVC reserves
   those identifiers for its intrinsics (C2169), so export under an alias. */
__declspec(dllexport) LONG WINAPI PykexInterlockedIncrement(LONG *Addres)
{
    return pykex_interlocked(Addres, 1);
}

__declspec(dllexport) LONG WINAPI PykexInterlockedDecrement(LONG *Addres)
{
    return pykex_interlocked(Addres, -1);
}

#pragma comment(linker, "/EXPORT:InterlockedIncrement=PykexInterlockedIncrement")
#pragma comment(linker, "/EXPORT:InterlockedDecrement=PykexInterlockedDecrement")


__declspec(dllexport) void WINAPI PyKexDebug(unsigned long long *out)
{
    PYKEX_TIB *teb = pykex_teb();
    unsigned char here;
    out[0] = (unsigned long long) GetModuleHandleW(NULL);
    out[1] = (unsigned long long) pykex_stack_reserve();
    out[2] = (unsigned long long) (teb ? (unsigned long long) teb->StackBase : 0);
    out[3] = (unsigned long long) (teb ? (unsigned long long) teb->StackLimit : 0);
    out[4] = (unsigned long long) (unsigned long long) (uintptr_t) &here;
}

BOOL WINAPI DllMain(HINSTANCE hinst, DWORD reason, LPVOID reserved)
{
    (void) hinst; (void) reason; (void) reserved;
    return TRUE;
}
