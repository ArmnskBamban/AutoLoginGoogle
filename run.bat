@echo off
REM Launcher untuk login_google.py dengan venv
cd /d "%~dp0"
call venv\Scripts\activate.bat
python login_google.py
pause
