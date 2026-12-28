@echo off
cd /d "%~dp0"
set PYTHONUNBUFFERED=1
"%~dp0venv\Scripts\python.exe" -m uvicorn main:app --host 0.0.0.0 --port 8002 >> uvicorn_out.log 2>&1
