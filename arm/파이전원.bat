@echo off
REM Raspberry Pi power (shutdown / reboot) UI
cd /d "%~dp0"
".venv\Scripts\python.exe" scripts\25_pi_power.py
if errorlevel 1 pause
