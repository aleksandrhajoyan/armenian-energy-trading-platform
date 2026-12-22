@echo off
setlocal DisableDelayedExpansion
if not exist "%~dp0..\.venv\Scripts\pythonw.exe" goto missing
if not exist "%~dp0launch_offline_demo.py" goto missing
start "" "%~dp0..\.venv\Scripts\pythonw.exe" -I -B "%~dp0launch_offline_demo.py"
if errorlevel 1 goto missing
exit /b 0

:missing
echo ARAM could not start. Check the local Python environment and launcher files.
pause
exit /b 1
