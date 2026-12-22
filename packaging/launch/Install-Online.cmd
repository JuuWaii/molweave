@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
py -3.11 -I -c "import venv" >nul 2>&1
if not errorlevel 1 (
    py -3.11 -I -B -X utf8 install.py
) else (
    py -3.12 -I -c "import venv" >nul 2>&1
    if not errorlevel 1 (
        py -3.12 -I -B -X utf8 install.py
    ) else (
        python -I -B -X utf8 install.py
    )
)
if errorlevel 1 (
    echo Install failed. CPython 3.11 or 3.12 x64 with venv is required.
    pause
    exit /b 1
)
pause
