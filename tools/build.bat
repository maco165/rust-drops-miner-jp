@echo off

REM Get the path of the folder that this one is in
for %%I in ("%~dp0..") do set "dirpath=%%~fI"

REM Check if the virtual environment exists
if not exist "%dirpath%\env" (
    echo:
    echo No virtual environment found! Run setup_env.bat to set it up first.
    echo:
    if not "%~1"=="--nopause" pause
    exit /b 1
)

REM Check if PyInstaller is installed in the virtual environment
if not exist "%dirpath%\env\scripts\pyinstaller.exe" (
    echo Installing PyInstaller...
    "%dirpath%\env\scripts\pip" install --require-hashes -r "%dirpath%\requirements\dev.lock.txt"
    if errorlevel 1 (
        echo:
        echo Failed to install PyInstaller.
        echo:
        if not "%~1"=="--nopause" pause
        exit /b 1
    )
)

REM The application keeps its settings and login next to the executable, and a build deletes
REM everything that's in there
if exist "%dirpath%\dist\Rust Drops Miner JP\settings.json" (
    echo:
    echo The application has been used from inside of the dist folder. Move its folder elsewhere first,
    echo because building would delete its settings and login.
    echo:
    if not "%~1"=="--nopause" pause
    exit /b 1
)

REM Look for DLLs only in the system folders from now on. Otherwise, PyInstaller also bundles
REM the copies of Windows DLLs that other applications (like a JDK) have available on PATH.
setlocal
set "PATH=%SystemRoot%\System32;%SystemRoot%"

REM Run PyInstaller with the specified build spec file
echo Building...
"%dirpath%\env\scripts\pyinstaller" --noconfirm --distpath "%dirpath%\dist" --workpath "%dirpath%\build" "%dirpath%\tools\build.spec"
if errorlevel 1 (
    echo:
    echo PyInstaller build failed.
    echo:
    if not "%~1"=="--nopause" pause
    exit /b 1
)

echo:
echo Build completed successfully.
echo:
if not "%~1"=="--nopause" pause
