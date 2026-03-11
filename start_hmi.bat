@echo off
:: Machine HMI Launcher
:: Place this file in Windows Startup folder or register with Task Scheduler.
::   Startup folder: C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Startup
::   Task Scheduler: trigger = "At log on", action = this script

title Machine HMI

:: Change to the project directory (edit this path if you move the project)
cd /d "%~dp0"

:: Optional: activate a virtual environment if one exists
if exist ".venv\Scripts\activate.bat" (
    call .venv\Scripts\activate.bat
)

:retry
echo Starting Machine HMI...
python main.py

:: If the HMI exits unexpectedly, wait 5 seconds then restart
echo HMI exited. Restarting in 5 seconds... (close this window to cancel)
timeout /t 5
goto retry
