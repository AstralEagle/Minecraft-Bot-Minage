@echo off
rem Ouvre l'interface graphique du bot de minage (sans fenetre console).
cd /d "%~dp0"
where pythonw >nul 2>nul
if errorlevel 1 (
    echo Python est introuvable. Installe Python 3.10+ et coche "Add python.exe to PATH".
    pause
    exit /b 1
)
start "" pythonw -m minage gui
