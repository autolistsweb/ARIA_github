@echo off
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (py -3 ARIA_Desktop_v7_GUI3COL.py) else (python ARIA_Desktop_v7_GUI3COL.py)
if errorlevel 1 pause
