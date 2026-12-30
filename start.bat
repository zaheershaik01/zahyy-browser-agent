@echo off
rem One click: opens the backend and the frontend in their own windows, then the app in your browser.
rem "call" with the full path keeps folder names with spaces or brackets (like this one) working.
start "Zahyy backend" /d "%~dp0" cmd /k call "%~dp0start-backend.bat"
rem Give the backend a head start so the UI connects on the first try.
timeout /t 8 /nobreak >nul
start "Zahyy frontend" /d "%~dp0" cmd /k call "%~dp0start-frontend.bat"
timeout /t 5 /nobreak >nul
start "" http://localhost:5173
