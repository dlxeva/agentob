@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -u tools\cs2\show_demo.py %*
if errorlevel 1 pause
