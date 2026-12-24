@echo off

REM Get the directory path of the script
set "dirpath=%~dp0"
if "%dirpath:~-1%" == "\" set "dirpath=%dirpath:~0,-1%"

REM Check if git is installed
git --version > nul 2>&1
if %errorlevel% NEQ 0 (
    echo:
    echo No git executable found in PATH!
    echo:
    pause
    exit /b 1
)

REM Create the virtual environment if it doesn't exist
if not exist "%dirpath%\env" (
    echo:
    echo Creating the env folder...
    python -m venv "%dirpath%\env"
    if errorlevel 1 (
        echo:
        echo No python executable found in PATH or failed to create virtual environment!
        echo:
        pause
        exit /b 1
    )
)

REM Install the requirements. The hash of everything is checked. Without --no-build-isolation,
REM pip also downloads the newest setuptools for building, and doesn't check that one.
echo:
echo Installing requirements.lock.txt...
"%dirpath%\env\scripts\python" -m pip install --require-hashes -r "%dirpath%\requirements-setup.lock.txt" && "%dirpath%\env\scripts\python" -m pip install --require-hashes --no-build-isolation -r "%dirpath%\requirements.lock.txt"
if %errorlevel% NEQ 0 (
    echo:
    echo Failed to install requirements.
    echo:
    pause
    exit /b 1
)

echo:
echo Environment setup completed successfully.
echo:
pause
