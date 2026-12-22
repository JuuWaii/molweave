@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
if not exist "runtime\python.exe" (
    echo Extract the entire portable ZIP first.
    if "%~1"=="" pause
    exit /b 1
)
"runtime\python.exe" -I -B -X utf8 xtb_setup.py %*
set "MW_EXIT=%ERRORLEVEL%"
if "%~1"=="" pause
exit /b %MW_EXIT%
