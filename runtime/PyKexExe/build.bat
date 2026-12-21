@echo off
rem ========================================================================
rem build.bat -- build PyKexExe (console + GUI variants), CRT-free, x64.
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
rem tests die with STATUS_STACK_OVERFLOW (W7-01), so 3,000,000 -- the larger
rem of the two official values -- was the first fix.  8 MB also satisfies
rem CPython 3.15's test_threadstate_set_stack_protection(), which builds a fake
rem stack 7,654,321 bytes below the stack pointer; on Windows 7 the loader puts
rem the stack just above a low-loaded image (top ~5 MB at a 3 MB reserve), so
rem the subtraction wraps below address 0 (W7-02).  See PyKexLdr/build.bat.
set CFLAGS=/nologo /O1 /GS- /W3 /D_UNICODE /DUNICODE /DWIN32_LEAN_AND_MEAN
set LFLAGS=/nologo /NODEFAULTLIB /MACHINE:X64 kernel32.lib /STACK:8388608

echo --- building PyKexExe.exe ^(console^) ---
cl %CFLAGS% PyKexExe.c /FePyKexExe.exe /link %LFLAGS% /SUBSYSTEM:CONSOLE /ENTRY:PykexEntryPoint || goto :fail

echo --- building PyKexExeW.exe ^(GUI^) ---
cl %CFLAGS% /DPYW7_GUI PyKexExe.c /FePyKexExeW.exe /link %LFLAGS% /SUBSYSTEM:WINDOWS /ENTRY:PykexEntryPoint || goto :fail

del /q *.obj 2>nul
echo OK: PyKexExe.exe PyKexExeW.exe
exit /b 0

:fail
echo BUILD FAILED
exit /b 1
