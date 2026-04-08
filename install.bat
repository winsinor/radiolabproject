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

:: ---- Create virtual environment ----
if not exist ".venv" (
    echo Creating virtual environment...
    python -m venv .venv
    if errorlevel 1 (
        echo ERROR: Failed to create virtual environment.
        pause
        exit /b 1
    )
)
echo [OK] Virtual environment ready.

:: ---- Use venv pip and python directly (avoids activation issues) ----
set VENV_PIP=%~dp0.venv\Scripts\pip.exe
set VENV_PYTHON=%~dp0.venv\Scripts\python.exe

:: ---- Upgrade pip, setuptools, wheel first ----
echo.
echo Upgrading pip, setuptools, wheel...
"%VENV_PYTHON%" -m pip install --upgrade pip setuptools wheel
if errorlevel 1 (
    echo ERROR: Failed to upgrade pip.
    pause
    exit /b 1
)
echo [OK] pip upgraded.

:: ---- Install packages one at a time for clear error messages ----
echo.
echo Installing pylogix...
"%VENV_PIP%" install pylogix==0.9.2
if errorlevel 1 ( echo ERROR: Failed to install pylogix. & pause & exit /b 1 )
echo [OK] pylogix installed.

echo.
echo Installing pyftpdlib...
"%VENV_PIP%" install pyftpdlib==1.5.9
if errorlevel 1 ( echo ERROR: Failed to install pyftpdlib. & pause & exit /b 1 )
echo [OK] pyftpdlib installed.

echo.
echo Installing PyQt5...
"%VENV_PIP%" install PyQt5==5.15.10
if errorlevel 1 ( echo ERROR: Failed to install PyQt5. & pause & exit /b 1 )
echo [OK] PyQt5 installed.

echo.
echo Installing Pillow...
"%VENV_PIP%" install Pillow==12.2.0 --only-binary=:all:
if errorlevel 1 ( echo ERROR: Failed to install Pillow. & pause & exit /b 1 )
echo [OK] Pillow installed.

:: ---- Verify all packages importable ----
echo.
echo Verifying installation...
"%VENV_PYTHON%" -c "import pylogix, ftplib, PyQt5, PIL; print('[OK] All packages verified.')"
if errorlevel 1 (
    echo ERROR: Package verification failed. Check errors above.
    pause
    exit /b 1
)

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
