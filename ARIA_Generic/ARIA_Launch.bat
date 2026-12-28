@echo off
REM ============================================================
REM ARIA_Launch.bat
REM
REM Always starts ARIA with Python 3.11 specifically — this is
REM the interpreter that has ufbx, trimesh, and pyaudio installed.
REM Double-clicking the .py file directly can launch whatever
REM Python is the system default instead (which has caused false
REM "needs ufbx" / "needs trimesh" errors even when both packages
REM are correctly installed under 3.11).
REM
REM This window ALWAYS stays open until you press a key — success
REM or failure — so a crash can never just flash and disappear.
REM Every run also writes aria_launch_log.txt next to this .bat,
REM so if the window does scroll past, the log still has it.
REM
REM Edit ARIA_SCRIPT below if you want to launch a different file
REM (e.g. switch back to ARIA_Desktop_v7_COMPLETE_FIXED.py while
REM testing). Defaults to the newest 3-column build.
REM ============================================================

setlocal enabledelayedexpansion
set ARIA_DIR=%~dp0
set ARIA_SCRIPT=ARIA_Desktop_v7_GUI3COL.py
set LOG_FILE=%ARIA_DIR%aria_launch_log.txt

cd /d "%ARIA_DIR%"
set "PYRUN="
for %%C in ("py -3" "python" "py -3.13" "py -3.12" "py -3.11" "py -3.10") do if not defined PYRUN (%%~C -c "import customtkinter" >nul 2>nul && set "PYRUN=%%~C")
if not defined PYRUN set "PYRUN=py -3"

echo ============================================== > "%LOG_FILE%"
echo ARIA launch log - %DATE% %TIME%               >> "%LOG_FILE%"
echo ============================================== >> "%LOG_FILE%"

echo Checking for Python 3.11 via the "py" launcher...
%PYRUN% -c "import sys; print(sys.version)" >>"%LOG_FILE%" 2>&1
if errorlevel 1 (
    echo.
    echo  [ERROR] Python 3.11 was not found via the "py" launcher.
    echo  Install it from https://www.python.org/downloads/release/python-3119/
    echo  or check that the Python launcher py.exe is on your PATH.
    echo.
    echo  Details written to: %LOG_FILE%
    goto :end
)

if not exist "%ARIA_DIR%%ARIA_SCRIPT%" (
    echo.
    echo  [ERROR] Could not find %ARIA_SCRIPT% in:
    echo    %ARIA_DIR%
    echo  Edit the ARIA_SCRIPT= line near the top of this .bat if your
    echo  main file has a different name.
    goto :end
)

echo Starting ARIA with Python 3.11...
echo (Any errors will be shown below AND saved to %LOG_FILE%)
echo.
%PYRUN% "%ARIA_DIR%%ARIA_SCRIPT%" 2>>"%LOG_FILE%"
set ARIA_EXIT=!errorlevel!

echo.                                   >> "%LOG_FILE%"
echo ARIA exited with code !ARIA_EXIT!  >> "%LOG_FILE%"

if not "!ARIA_EXIT!"=="0" (
    echo.
    echo  ARIA exited with an error ^(code !ARIA_EXIT!^). See above,
    echo  and the full log at: %LOG_FILE%
) else (
    echo.
    echo  ARIA closed normally.
)

:end
echo ------------------------------------------------
echo Press any key to close this window...
pause >nul
endlocal
