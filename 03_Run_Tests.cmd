@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "RUNNER=runtime\python.exe"
if not exist "%RUNNER%" set "RUNNER=.venv\Scripts\python.exe"
if not exist "%RUNNER%" set "RUNNER=python"
"%RUNNER%" -X utf8 -m pytest tests -q -p no:cacheprovider %*
set "RESULT=%ERRORLEVEL%"
popd
pause
exit /b %RESULT%
