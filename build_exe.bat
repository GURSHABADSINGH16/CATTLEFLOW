@echo off
rem ---------------------------------------------------------------
rem  Builds CattleFlow.exe, installs it into C:\CattleFlow and puts
rem  a shortcut on the Desktop.  Double-click this file to run it.
rem
rem  Your data (C:\ShopData\shop.db) is NEVER touched by this script.
rem  Run it again any time the program code has changed.
rem ---------------------------------------------------------------
cd /d "%~dp0"

echo.
echo [1/4] Checking that the needed files are here...
for %%F in (app_main.py new_sale.py schema.sql cattleflow.ico) do (
    if not exist "%%F" (
        echo   MISSING: %%F   - copy it into this folder and run again.
        pause
        exit /b 1
    )
)

echo.
echo [2/4] Installing the packaging tool (needs internet, first time only)...
py -m pip install --upgrade pyinstaller
if errorlevel 1 (
    echo   Could not install PyInstaller. See the message above.
    pause
    exit /b 1
)

echo.
echo [3/4] Building CattleFlow (this takes a few minutes)...
py -m PyInstaller --noconfirm --clean --windowed --name CattleFlow --icon cattleflow.ico --add-data "schema.sql;." app_main.py
if errorlevel 1 (
    echo.
    echo   THE BUILD FAILED. Copy the text above and send it to Claude.
    pause
    exit /b 1
)

echo.
echo [4/4] Installing into C:\CattleFlow and making the Desktop shortcut...
robocopy "dist\CattleFlow" "C:\CattleFlow" /MIR /NFL /NDL /NJH /NJS /NP >nul
if %errorlevel% GEQ 8 (
    echo   Could not copy the program into C:\CattleFlow. Close CattleFlow if it is open, then run again.
    pause
    exit /b 1
)
powershell -NoProfile -Command "$s = (New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop') + '\CattleFlow.lnk'); $s.TargetPath = 'C:\CattleFlow\CattleFlow.exe'; $s.WorkingDirectory = 'C:\CattleFlow'; $s.IconLocation = 'C:\CattleFlow\CattleFlow.exe'; $s.Save()"

echo.
echo ===============================================================
echo  DONE.  Start CattleFlow from the new icon on your Desktop.
echo  Program:  C:\CattleFlow        Your data:  C:\ShopData\shop.db
echo ===============================================================
pause
