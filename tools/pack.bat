@echo off
setlocal
for %%I in ("%~dp0..") do set "dirpath=%%~fI"
cd /d "%dirpath%"

REM Check for uncommitted changes first, as the build takes a while
REM Always start from a fresh build, so that the licenses match what's inside the executable
if exist "%dirpath%\env\scripts\python.exe" "%dirpath%\env\scripts\python" "%dirpath%\tools\pack.py" --check || goto end
call "%dirpath%\tools\build.bat" --nopause && "%dirpath%\env\scripts\python" "%dirpath%\tools\pack.py"
:end
set "status=%errorlevel%"
if not "%~1"=="--nopause" pause
exit /b %status%
