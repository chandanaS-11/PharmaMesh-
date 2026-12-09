
@echo off
cd /d "%~dp0backend"

if not exist venv\Scripts\activate.bat (
    echo Creating virtual environment...
    python -m venv venv
)

call venv\Scripts\activate.bat

echo Starting PharmaMesh+ backend...
echo.

uvicorn app.main:app --reload --port 8000

pause

