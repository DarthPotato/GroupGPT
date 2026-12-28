@echo off
rem Double-click this to open GroupGPT. It installs Python first if this PC doesn't have it.
setlocal
title GroupGPT
if not exist "%~dp0GroupGPT.pyw" goto zipped
cd /d "%~dp0"
call :find
if defined PYW goto run
if "%~1"=="find" (echo no Python found& exit /b 1)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_python.ps1"
if errorlevel 1 exit /b 1
call :find
if defined PYW goto run
echo Python was installed, but GroupGPT can't find it yet. Restart the PC and open this file again.
pause
exit /b 1

:run
if "%~1"=="find" (echo %PYW%& exit /b 0)
start "" "%PYW%" "%~dp0GroupGPT.pyw"
exit /b 0

:zipped
echo Please extract the whole zip first (right-click it, Extract All), then open this file in the new folder.
pause
exit /b 1

:find
set "PYW="
if defined GROUPGPT_NO_PYTHON goto :eof
for %%V in (3.12 3.13) do if not defined PYW for /f "delims=" %%P in ('py -%%V -c "import sys, os; print(os.path.join(os.path.dirname(sys.executable), 'pythonw.exe'))" 2^>nul') do if exist "%%P" set "PYW=%%P"
for %%D in (Python312 Python313) do if not defined PYW if exist "%LOCALAPPDATA%\Programs\Python\%%D\pythonw.exe" set "PYW=%LOCALAPPDATA%\Programs\Python\%%D\pythonw.exe"
goto :eof
