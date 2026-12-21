@echo off
rem win7_check.bat -- one pass over a release tree on the Win7 target machine.
rem
rem   tools\win7_check.bat D:\Code\PythonWin7\Python312
rem   tools\win7_check.bat D:\Code\PythonWin7\Python315 --only w701,w702
rem
rem The host interpreter that runs the harnesses is picked in this order:
rem   %PYW7_TEST_PY%, then the py launcher, then the sibling release tree
rem   (the 3.12 tree drives the 3.15 tests and the other way round).  Never the
rem   tree under test: a broken tree must not be able to hide its own failure.
rem Reports land in logs\ as UTF-8; a Win7 console is cp936 and truncates.
setlocal enabledelayedexpansion

rem capture this script's directory first: `shift` below overwrites %0
set "ROOT=%~dp0"

if "%~1"=="" (
  echo usage: tools\win7_check.bat ^<TREE^> [args passed to win7_probes.py]
  exit /b 2
)
set "TREE=%~dpnx1"
if "%TREE:~-1%"=="\" set "TREE=%TREE:~0,-1%"
set "PARENT=%~dp1"
if "%PARENT:~-1%"=="\" set "PARENT=%PARENT:~0,-1%"
shift
set "EXTRA="
:args
if "%~1"=="" goto argsdone
set "EXTRA=%EXTRA% %~1"
shift
goto args
:argsdone

set "OUT=%ROOT%..\logs"
if not exist "%OUT%" mkdir "%OUT%"

set "DRIVER=%PYW7_TEST_PY%"
if not defined DRIVER (
  where py >nul 2>nul
  if not errorlevel 1 for /f "delims=" %%i in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do set "DRIVER=%%i"
)
if not defined DRIVER call :trydrv "%PARENT%\Python315\python.exe"
if not defined DRIVER call :trydrv "%PARENT%\Python313\python.exe"
if not defined DRIVER call :trydrv "%PARENT%\Python312\python.exe"
if not defined DRIVER call :trydrv "%PARENT%\Python311\python.exe"
if not defined DRIVER (
  echo no host interpreter found; set PYW7_TEST_PY to one and re-run
  exit /b 2
)

echo driver: %DRIVER%
echo tree:   %TREE%

echo === defect probes ===
"%DRIVER%" "%ROOT%..\tests\win7_probes.py" --tree "%TREE%" --report "%OUT%\probes.txt"%EXTRA%
set "RC_PROBE=%ERRORLEVEL%"

echo === environment isolation ===
"%DRIVER%" "%ROOT%..\tests\test_isolation.py" --tree "%TREE%"
set "RC_ISO=%ERRORLEVEL%"

echo === acceptance suite ===
"%DRIVER%" "%ROOT%..\tests\test_win7_tree.py" --tree "%TREE%" --report "%OUT%\suite.txt"
set "RC_SUITE=%ERRORLEVEL%"

echo.
echo probes=%RC_PROBE% isolation=%RC_ISO% suite=%RC_SUITE%
echo reports in %OUT%
if not "%RC_PROBE%%RC_ISO%%RC_SUITE%"=="000" exit /b 1
exit /b 0

:trydrv
rem use a sibling tree as the driver, never the tree under test
if not exist "%~1" exit /b 0
if /i "%~1"=="%TREE%\python.exe" exit /b 0
set "DRIVER=%~1"
exit /b 0
