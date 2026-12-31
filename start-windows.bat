@echo off
rem Start the app on Windows. Another port: run  set PORT=8090  first (remembered for next time).
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (py -3 start.py) else (python start.py)
if not "%CI%"=="true" pause
