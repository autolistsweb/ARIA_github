@echo off
cd /d "%~dp0"
set PYRUN=py -3
where py >nul 2>nul || set PYRUN=python
%PYRUN% aria_first_user.py
%PYRUN% aria_machine_setup.py --yes
pause
