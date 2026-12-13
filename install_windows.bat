@echo off
setlocal
cd /d "%~dp0"

echo Installing ZST Editor Bridge...
py -3 -m pip install .
if errorlevel 1 (
    echo.
    echo Installation failed. Make sure Python 3.11+ and the Python Launcher are installed.
    pause
    exit /b 1
)

echo.
echo Registering .zst double-click handler for the current Windows user...
py -3 -m zst_editor_bridge.cli install-association
if errorlevel 1 (
    echo.
    echo File association setup failed.
    pause
    exit /b 1
)

echo.
echo Done. Double-click a DDS-based .zst file to open it in Paint.NET.
echo If Windows asks which app to use, choose ZST Editor Bridge (Paint.NET).
pause
