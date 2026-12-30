@echo off
rem Starts the React (Vite) frontend on http://localhost:5173. Works from any folder.
cd /d "%~dp0frontend"

if not exist "node_modules" (
    echo First run: installing frontend packages...
    call npm install || goto :error
)

echo Starting frontend on http://localhost:5173  (press Ctrl+C to stop)
call npm run dev
goto :eof

:error
echo.
echo npm install failed. Check that Node.js 20+ is installed.
pause
