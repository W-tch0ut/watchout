@echo off
REM Labeling UI (easy version)
cd /d "%~dp0"
".venv\Scripts\python.exe" scripts\24_label_ui.py
if errorlevel 1 pause
