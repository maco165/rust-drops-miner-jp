@echo off
setlocal
cd /d "%~dp0"

REM Check for uncommitted changes first, as the build takes a while
REM Always start from a fresh build, so that the licenses match what's inside the executable
if exist "%~dp0env\scripts\python.exe" "%~dp0env\scripts\python" "%~dp0pack.py" --check || goto end
call "%~dp0build.bat" --nopause && "%~dp0env\scripts\python" "%~dp0pack.py"
:end
set "status=%errorlevel%"
if not "%~1"=="--nopause" pause
exit /b %status%
