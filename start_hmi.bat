@echo off
:: Machine HMI Launcher
:: Place this file in Windows Startup folder or register with Task Scheduler.
::   Startup folder: C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Startup
::   Task Scheduler: trigger = "At log on", action = this script

title Machine HMI

:: Change to the project directory
cd /d "%~dp0"

:: Use venv Python directly if it exists, otherwise fall back to system Python
if exist "%~dp0.venv\Scripts\python.exe" (
    set PYTHON="%~dp0.venv\Scripts\python.exe"
) else (
    set PYTHON=python
)

:retry
echo Starting Machine HMI...
%PYTHON% main.py

:: If the HMI exits unexpectedly, wait 5 seconds then restart
echo HMI exited. Restarting in 5 seconds... (close this window to cancel)
timeout /t 5
goto retry
