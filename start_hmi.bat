@echo off
:: Machine HMI Launcher
:: Place this file in Windows Startup folder or register with Task Scheduler.
::   Startup folder: C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Startup
::   Task Scheduler: trigger = "At log on", action = this script

title Machine HMI

:: Change to the project directory
cd /d "%~dp0"

:: Use venv Python if it exists AND works; fall back to system Python otherwise.
:: A copied venv has python.exe present but pointing to the original machine's
:: Python install path, which won't exist here — test execution, not just presence.
set PYTHON=python
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" --version >nul 2>&1
    if not errorlevel 1 set PYTHON="%~dp0.venv\Scripts\python.exe"
)

:retry
echo Starting Machine HMI...
%PYTHON% main.py
set HMI_EXIT=%errorlevel%

:: Exit code 2 = intentional "Exit to Desktop" — do not restart
if "%HMI_EXIT%"=="2" (
    echo HMI exited to desktop.
    exit /b 0
)

:: Any other exit: wait 5 seconds then restart automatically
echo HMI exited (code %HMI_EXIT%). Restarting in 5 seconds... (close this window to cancel)
timeout /t 5
goto retry
