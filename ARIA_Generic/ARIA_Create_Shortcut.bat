@echo off
REM Makes an ARIA shortcut on this user's desktop. Works from wherever this folder is.
set "HERE=%~dp0"
if "%HERE:~-1%"=="\" set "HERE=%HERE:~0,-1%"
if not exist "%HERE%\ARIA_Launch.vbs" (
    echo ERROR: ARIA_Launch.vbs is not next to this file.
    pause
    exit /b 1
)
powershell -NoProfile -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'ARIA.lnk')); $s.TargetPath=Join-Path '%HERE%' 'ARIA_Launch.vbs'; $s.WorkingDirectory='%HERE%'; if (Test-Path (Join-Path '%HERE%' 'aria_icon.ico')) { $s.IconLocation=(Join-Path '%HERE%' 'aria_icon.ico')+',0' }; $s.Save()"
if errorlevel 1 ( echo Could not create the shortcut. & pause & exit /b 1 )
echo Shortcut "ARIA" created on your desktop.
pause
