@echo off
rem Starts the FastAPI backend on http://127.0.0.1:8765. Works from any folder; no activation needed.
cd /d "%~dp0backend"

if not exist ".venv\Scripts\python.exe" (
    echo First run: creating the Python environment and installing packages...
    python -m venv .venv || goto :error
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :error
    ".venv\Scripts\python.exe" -m playwright install chromium || goto :error
)

echo Starting backend on http://127.0.0.1:8765  (press Ctrl+C to stop)
".venv\Scripts\python.exe" run.py
goto :eof

:error
echo.
echo Setup failed. Check that Python 3.11+ is installed and on PATH.
pause
