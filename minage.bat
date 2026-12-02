@echo off
setlocal
rem Lanceur du bot de minage. Double-cliquer, ou : minage.bat run galerie_1 [--loop]
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONIOENCODING=utf-8

where python >nul 2>nul
if errorlevel 1 (
    echo Python est introuvable. Installe Python 3.10+ et coche "Add python.exe to PATH".
    pause
    exit /b 1
)

rem Arguments passes en ligne de commande : on les transmet directement.
if not "%~1"=="" (
    python -m minage %*
    exit /b %errorlevel%
)

:menu
cls
echo ==========================================
echo         MINAGE - bot de minage
echo ==========================================
echo.
echo   1. Lancer un path (enregistrer / lire)
echo   2. Lancer un path en boucle
echo   3. Tester la lecture de l'ecran F3 (probe)
echo   4. Calibrer la souris (calibrate)
echo   5. Capturer l'ecran du jeu (snapshot)
echo   6. Apprendre la police F3 (learnfont, a faire en premier)
echo   7. Quitter
echo.
if exist "paths\*.json" (
    echo Paths existants :
    for %%f in ("paths\*.json") do echo    - %%~nf
    echo.
)
set "choice="
set /p "choice=Choix : "

if "%choice%"=="1" goto run
if "%choice%"=="2" goto runloop
if "%choice%"=="3" goto probe
if "%choice%"=="4" goto calibrate
if "%choice%"=="5" goto snapshot
if "%choice%"=="6" goto learnfont
if "%choice%"=="7" exit /b 0
goto menu

:run
call :askpath || goto menu
python -m minage run "%pathname%"
pause
goto menu

:runloop
call :askpath || goto menu
python -m minage run "%pathname%" --loop
pause
goto menu

:probe
python -m minage probe
pause
goto menu

:calibrate
python -m minage calibrate
pause
goto menu

:snapshot
python -m minage snapshot
pause
goto menu

:learnfont
python -m minage learnfont
pause
goto menu

:askpath
set "pathname="
set /p "pathname=Nom du path (nouveau ou existant) : "
if "%pathname%"=="" exit /b 1
exit /b 0
