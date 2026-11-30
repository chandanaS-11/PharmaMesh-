
@echo off
cd /d "%~dp0frontend"

if not exist node_modules (
    echo Installing frontend dependencies...
    call npm ci
)

echo.
echo PharmaMesh+ Dashboard: http://localhost:5173
echo.

call npm run dev

pause
