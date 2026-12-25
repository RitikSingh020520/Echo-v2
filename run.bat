@echo off
rem Debug ke liye (console dikhega). Roz ke liye iski zaroorat nahi: Echo login par apne aap chalta hai.
cd /d "%~dp0"
.venv\Scripts\python.exe run_echo.py --show
if errorlevel 1 pause
