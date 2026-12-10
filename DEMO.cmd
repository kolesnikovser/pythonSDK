@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONDONTWRITEBYTECODE=1
set "PYTHONPATH=%CD%\src"
if exist "runtime\python.exe" (
    set "PY=runtime\python.exe"
    set "PYTHONNOUSERSITE=1"
    set "PYTHONHOME=%CD%\runtime"
    goto check
)
set "PY=.venv\Scripts\python.exe"
if exist "%PY%" goto check
where uv >nul 2>nul
if errorlevel 1 goto pip
echo Preparing Python 3.12 and demo dependencies...
uv sync --python 3.12 --frozen --extra demo
if errorlevel 1 goto failed
goto check
:pip
echo Preparing a local Python environment...
python -m venv .venv
if errorlevel 1 goto failed
"%PY%" -m pip install ".[demo]"
if errorlevel 1 goto failed
:check
if /i "%~1"=="console" goto console
"%PY%" -c "import tkinter"
if errorlevel 1 goto console
"%PY%" -m demo --gui
if not errorlevel 1 exit /b 0
:console
"%PY%" -m demo
if errorlevel 1 goto failed
if /i not "%~2"=="auto" pause
exit /b 0
:failed
echo Setup failed. See README.md. Use Python 3.12 or newer.
pause
exit /b 1
