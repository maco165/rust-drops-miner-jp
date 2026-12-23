@echo off
setlocal
cd /d "%~dp0"

REM Always start from a fresh build, so that the licenses match what's inside the executable
call "%~dp0build.bat" --nopause && "%~dp0env\scripts\python" "%~dp0pack.py"
set "status=%errorlevel%"
if not "%~1"=="--nopause" pause
exit /b %status%
