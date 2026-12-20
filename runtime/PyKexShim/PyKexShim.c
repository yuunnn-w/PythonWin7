// ============================================================================
// PyKexShim.dll -- fallback IAT-redirect target when the VxKex runtime
// (KxBase.dll) is NOT used.
//
// Exports the two kernel32 functions that python314.dll / python314t.dll
// import and that bare Windows 7 lacks:
//
//   AddDllDirectory     -- Win8+.  Here: appends the directory to the PATH
//                          environment variable (standard LoadLibrary search
//                          picks it up from there) and returns a non-NULL
//                          simulated cookie.  NULL only on hard failure,
//                          matching real semantics.
//   RemoveDllDirectory  -- Win8+.  Here: validates the cookie and returns
//                          TRUE (PATH entries are left in place; documented
//                          limitation of the fallback route).
//
// The packaging step (build_pack.py) patches the IAT of python314*.dll to
// import from PyKexShim.dll instead of KxBase.dll when this fallback is
// selected.  CRT-free, imports kernel32 only.
// ============================================================================

#include <windows.h>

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

BOOL WINAPI DllMain(HINSTANCE hinst, DWORD reason, LPVOID reserved)
{
    (void) hinst; (void) reason; (void) reserved;
    return TRUE;
}
