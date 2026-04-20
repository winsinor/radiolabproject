@echo off
:: Machine HMI Installation Script
:: Run once as Administrator to install dependencies and configure autostart.
::
:: OFFLINE INSTALL: Copy your downloaded packages folder (from the internet PC)
:: into the same directory as this script and name it "packages".
:: Example layout:
::   install.bat
::   packages\pylogix-0.9.2-py3-none-any.whl
::   packages\PyQt5-5.15.10-...whl
::   packages\Pillow-...whl
::   (etc.)

title Machine HMI Installer
echo ============================================================
echo  Machine HMI Installer
echo ============================================================
echo.

:: ---- Check Python ----
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python is not installed or not on PATH.
    echo Please install Python 3.9+ and ensure "Add Python to PATH" is checked.
    pause
    exit /b 1
)
echo [OK] Python found.

:: ---- Detect offline packages folder ----
set PACKAGES_DIR=%~dp0packages
set OFFLINE_FLAGS=
if exist "%PACKAGES_DIR%" (
    echo [OK] Offline packages folder found: %PACKAGES_DIR%
    set OFFLINE_FLAGS=--no-index --find-links="%PACKAGES_DIR%"
) else (
    echo [INFO] No 'packages' folder found — will install from the internet.
)

:: ---- Create virtual environment (--without-pip avoids ensurepip hang) ----
if not exist ".venv" (
    echo.
    echo Creating virtual environment...
    python -m venv .venv --without-pip
    if errorlevel 1 (
        echo ERROR: Failed to create virtual environment.
        pause
        exit /b 1
    )
)
echo [OK] Virtual environment ready.

:: ---- Use venv python directly ----
set VENV_PYTHON=%~dp0.venv\Scripts\python.exe

:: ---- Bootstrap pip into the venv ----
echo.
echo Bootstrapping pip...
"%VENV_PYTHON%" -m ensurepip --upgrade >nul 2>&1
if errorlevel 1 (
    :: ensurepip failed (can happen on some installs) — try getting pip from packages folder
    if exist "%PACKAGES_DIR%" (
        for /f "delims=" %%f in ('dir /b "%PACKAGES_DIR%\pip-*.whl" 2^>nul') do (
            "%VENV_PYTHON%" "%%PACKAGES_DIR%%\%%f/pip" install --no-index --find-links="%PACKAGES_DIR%" pip setuptools wheel >nul 2>&1
        )
    )
)
"%VENV_PYTHON%" -m pip --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Could not bootstrap pip into the virtual environment.
    echo If installing offline, ensure the 'packages' folder contains pip wheel files.
    pause
    exit /b 1
)
echo [OK] pip ready.

set VENV_PIP=%~dp0.venv\Scripts\pip.exe

:: ---- Upgrade pip, setuptools, wheel ----
echo.
echo Upgrading pip, setuptools, wheel...
"%VENV_PIP%" install --upgrade pip setuptools wheel %OFFLINE_FLAGS%
if errorlevel 1 (
    echo ERROR: Failed to upgrade pip/setuptools/wheel.
    pause
    exit /b 1
)
echo [OK] pip upgraded.

:: ---- Install packages ----
echo.
echo Installing pylogix...
"%VENV_PIP%" install pylogix==0.9.2 %OFFLINE_FLAGS%
if errorlevel 1 ( echo ERROR: Failed to install pylogix. & pause & exit /b 1 )
echo [OK] pylogix installed.

echo.
echo Installing PyQt5...
"%VENV_PIP%" install PyQt5==5.15.10 %OFFLINE_FLAGS%
if errorlevel 1 ( echo ERROR: Failed to install PyQt5. & pause & exit /b 1 )
echo [OK] PyQt5 installed.

echo.
echo Installing Pillow...
"%VENV_PIP%" install Pillow==12.2.0 --only-binary=:all: %OFFLINE_FLAGS%
if errorlevel 1 ( echo ERROR: Failed to install Pillow. & pause & exit /b 1 )
echo [OK] Pillow installed.

:: ---- Verify all packages importable ----
echo.
echo Verifying installation...
"%VENV_PYTHON%" -c "import pylogix, PyQt5, PIL; print('[OK] All packages verified.')"
if errorlevel 1 (
    echo ERROR: Package verification failed. Check errors above.
    pause
    exit /b 1
)

:: ---- Create photo watch directory ----
echo.
set PHOTO_DIR=C:\MachinePhotos
if not exist "%PHOTO_DIR%" (
    mkdir "%PHOTO_DIR%"
    echo [OK] Created photo watch directory: %PHOTO_DIR%
) else (
    echo [OK] Photo watch directory already exists: %PHOTO_DIR%
)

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
