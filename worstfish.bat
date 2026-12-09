@echo off
rem WORSTFISH launcher. Point your chess bot app at this file (UCI).
rem Prefer worstfish.exe; this bat exists for apps that like .bat files.
setlocal
cd /d "%~dp0"

if exist "worstfish.exe" (
    "worstfish.exe" %*
    goto :eof
)

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" "worstfish.py" %*
    goto :eof
)

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 "worstfish.py" %*
    goto :eof
)

python "worstfish.py" %*
