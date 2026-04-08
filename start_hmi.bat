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
:: Free port 21 if anything is still holding it from a previous run.
:: netstat finds the PID listening on :21, taskkill ends that process.
echo Checking port 21...
for /f "tokens=5" %%P in ('netstat -ano 2^>nul ^| findstr " :21 " ^| findstr "LISTENING"') do (
    echo Releasing port 21 held by PID %%P
    taskkill /F /PID %%P >nul 2>&1
)
:: Give Windows 2 seconds to fully release the socket before we bind it again
timeout /t 2 /nobreak >nul

echo Starting Machine HMI...
%PYTHON% main.py

:: If the HMI exits unexpectedly, wait 5 seconds then restart
echo HMI exited. Restarting in 5 seconds... (close this window to cancel)
timeout /t 5
goto retry
