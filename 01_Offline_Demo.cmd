@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "RUNNER=runtime\python.exe"
if not exist "%RUNNER%" set "RUNNER=.venv\Scripts\python.exe"
if not exist "%RUNNER%" set "RUNNER=python"
"%RUNNER%" -X utf8 launch.py --demo %*
set "RESULT=%ERRORLEVEL%"
popd
if not "%RESULT%"=="0" pause
exit /b %RESULT%
