@echo off
REM Photo collection UI (wrist camera = 1, rotated 90)
cd /d "%~dp0"
set MOBILE_ARM_CAMERA=1
set MOBILE_ARM_CAMERA_ROTATE=90
".venv\Scripts\python.exe" scripts\23_collect_ui.py
if errorlevel 1 pause
