@echo off
rem ========================================================================
rem build.bat -- build PyKexBoot.dll, CRT-free, x64, kernel32 imports only.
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

set CFLAGS=/nologo /O1 /GS- /W3 /D_UNICODE /DUNICODE /DWIN32_LEAN_AND_MEAN
set LFLAGS=/nologo /NODEFAULTLIB /MACHINE:X64 /DLL kernel32.lib

rem refresh the generated redirect table (single source: pywin7gate.fixers)
py -3 ..\..\tools\gen_redirects.py >nul 2>nul
if errorlevel 1 python ..\..\tools\gen_redirects.py >nul 2>nul
if not exist redirects_gen.inc (
    echo redirects_gen.inc missing -- run tools\gen_redirects.py first
    exit /b 1
)

echo --- building PyKexBoot.dll ---
cl %CFLAGS% PyKexBoot.c /FePyKexBoot.dll /link %LFLAGS% /ENTRY:DllMain || goto :fail

del /q *.obj *.exp *.lib 2>nul
echo OK: PyKexBoot.dll
exit /b 0

:fail
echo BUILD FAILED
exit /b 1
