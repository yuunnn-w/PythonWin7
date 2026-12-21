@echo off
rem ========================================================================
rem build.bat -- build PyKexLdr (console + GUI variants), CRT-free, x64.
rem Requires Visual Studio 2022 (vcvars64). Edit VCVARS below if installed
rem elsewhere.
rem ========================================================================
setlocal
set VCVARS=C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat
if not exist "%VCVARS%" (
    echo vcvars64.bat not found at:
    echo   %VCVARS%
    echo Edit VCVARS in this script to point at your VS2022 installation.
    exit /b 1
)
call "%VCVARS%" >nul
if errorlevel 1 exit /b 1

rem /STACK -- the PE stack reserve decides where the loader puts the main
rem thread's stack, and CPython decides "is there room for another C frame?"
rem from the stack limits: with the MSVC default of 1 MB the deep-recursion
rem tests (test_call test_super_deep, test_descr, test_isinstance) die with
rem STATUS_STACK_OVERFLOW (W7-01), so 3,000,000 -- the larger of the two
rem official values (2,000,000 on CPython 3.12, 3,000,000 on 3.15) -- was the
rem first fix.  8 MB is what it takes to also satisfy CPython 3.15's
rem test_threadstate_set_stack_protection(): that test builds a fake stack
rem 7,654,321 bytes below the current stack pointer, and on Windows 7 the
rem loader places the stack just above a low-loaded image (top ~5 MB with a
rem 3 MB reserve), so the subtraction wraps below address 0 and the sanity
rem assert in _testinternalcapi.c fires (W7-02).  8 MB puts the top near
rem 10 MB, clear of the wrap.  Reserve costs address space only; the commit
rem stays at 4,096.
set CFLAGS=/nologo /O1 /GS- /W3 /D_UNICODE /DUNICODE /DWIN32_LEAN_AND_MEAN
set LFLAGS=/nologo /NODEFAULTLIB /MACHINE:X64 kernel32.lib /STACK:8388608

echo --- building PyKexLdr.exe ^(console^) ---
cl %CFLAGS% PyKexLdr.c /FePyKexLdr.exe /link %LFLAGS% /SUBSYSTEM:CONSOLE /ENTRY:PykexEntryPoint || goto :fail

echo --- building PyKexLdrW.exe ^(GUI^) ---
cl %CFLAGS% /DPYW7_GUI PyKexLdr.c /FePyKexLdrW.exe /link %LFLAGS% /SUBSYSTEM:WINDOWS /ENTRY:PykexEntryPoint || goto :fail

del /q *.obj 2>nul
echo OK: PyKexLdr.exe PyKexLdrW.exe
exit /b 0

:fail
echo BUILD FAILED
exit /b 1
