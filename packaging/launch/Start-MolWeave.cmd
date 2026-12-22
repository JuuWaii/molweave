@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
set "MW_PY=runtime\python.exe"
if not exist runtime\ set "MW_PY=.venv\Scripts\python.exe"
if not exist "%MW_PY%" (
    echo Extract the entire ZIP first. In the source edition run Install-Online.cmd first.
    goto failed
)
"%MW_PY%" -I -B -X utf8 start.py %*
if errorlevel 1 goto failed
exit /b 0
:failed
echo Start failed. See START-HERE.txt.
if "%~1"=="" pause
exit /b 1
