@echo off
:: Machine HMI Installation Script
:: Run once as Administrator to install dependencies and configure autostart.

title Machine HMI Installer
echo ============================================================
echo  Machine HMI Installer
echo ============================================================
echo.

:: ---- Check Python ----
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python is not installed or not on PATH.
    echo Please install Python 3.9+ from https://python.org and re-run.
    pause
    exit /b 1
)
echo [OK] Python found.

:: ---- Optional: create virtual environment ----
if not exist ".venv" (
    echo Creating virtual environment...
    python -m venv .venv
)
call .venv\Scripts\activate.bat
echo [OK] Virtual environment activated.

:: ---- Install Python dependencies ----
echo Installing Python dependencies...
pip install --upgrade pip setuptools wheel
pip install pylogix==0.9.2
pip install pyftpdlib==1.5.9
pip install PyQt5==5.15.10
pip install Pillow==11.1.0 --only-binary=:all:
if errorlevel 1 (
    echo ERROR: Failed to install dependencies.
    pause
    exit /b 1
)
echo [OK] Dependencies installed.

:: ---- Create FTP root directory ----
echo.
set FTP_ROOT=C:\FTPRoot
if not exist "%FTP_ROOT%" (
    mkdir "%FTP_ROOT%"
    echo [OK] Created FTP root directory: %FTP_ROOT%
) else (
    echo [OK] FTP root directory already exists: %FTP_ROOT%
)

:: ---- Open Windows Firewall for FTP ----
echo.
echo Opening Windows Firewall for FTP (port 21 + passive ports 60000-60100)...
netsh advfirewall firewall add rule name="Machine HMI FTP" protocol=TCP dir=in localport=21 action=allow >nul 2>&1
netsh advfirewall firewall add rule name="Machine HMI FTP Passive" protocol=TCP dir=in localport=60000-60100 action=allow >nul 2>&1
echo [OK] Firewall rules added (or already exist).

:: ---- Register autostart via Windows Task Scheduler ----
echo.
echo Registering HMI autostart in Task Scheduler...
set SCRIPT_DIR=%~dp0
set SCRIPT_PATH=%SCRIPT_DIR%start_hmi.bat

schtasks /create /tn "MachineHMI" /tr "\"%SCRIPT_PATH%\"" /sc onlogon /rl highest /f >nul 2>&1
if errorlevel 1 (
    echo WARNING: Could not create Task Scheduler entry (run as Administrator to fix).
    echo You can also manually copy start_hmi.bat to:
    echo   C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Startup
) else (
    echo [OK] Task Scheduler entry created: "MachineHMI" (runs at logon).
)

echo.
echo ============================================================
echo  Installation complete!
echo  Edit config.json to set your PLC IP address and tag names.
echo  Then run start_hmi.bat or reboot to launch the HMI.
echo ============================================================
pause
