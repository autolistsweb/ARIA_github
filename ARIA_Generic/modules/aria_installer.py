"""Turn a built program folder into a real Windows installer (<name>_setup.exe) using IExpress,
which ships with every Windows 10/11 -- nothing to install, no admin rights needed.

setup.exe  ->  extracts install.bat + payload.zip  ->  install.bat unpacks to
%LOCALAPPDATA%\\Programs\\<name>, installs requirements, makes a Desktop shortcut and an uninstall.bat.
Env overrides for testing: ARIA_INSTALL_DIR (target folder), ARIA_NO_SHORTCUT=1.
"""
import os, sys, zipfile, tempfile, shutil, subprocess, time

INSTALL_BAT = r"""@echo off
setlocal enabledelayedexpansion
set "NAME=__NAME__"
set "DEST=%LOCALAPPDATA%\Programs\%NAME%"
if defined ARIA_INSTALL_DIR set "DEST=%ARIA_INSTALL_DIR%"
echo Installing %NAME% to "%DEST%" ...
mkdir "%DEST%" 2>nul
powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -Force -LiteralPath '%~dp0payload.zip' -DestinationPath '%DEST%'"
if errorlevel 1 ( powershell -NoProfile -Command "Add-Type -AssemblyName PresentationFramework; [void][System.Windows.MessageBox]::Show('Could not unpack %NAME%.','%NAME% Setup')" & exit /b 1 )
set "PYOK=0"
py -3 --version >nul 2>&1 && set "PYOK=1"
set "MSG=%NAME% is installed. Start it from the Desktop shortcut."
if "%PYOK%"=="0" set "MSG=%NAME% was copied, but Python 3 is missing. Install it from python.org (tick Add python.exe to PATH), then start %NAME% from the Desktop shortcut."
if "%PYOK%"=="1" if exist "%DEST%\requirements.txt" (
  for %%F in ("%DEST%\requirements.txt") do if %%~zF GTR 0 (
    echo Installing requirements ...
    py -3 -m pip install -r "%DEST%\requirements.txt" >> "%DEST%\install.log" 2>&1
  )
)
> "%DEST%\uninstall.bat" (
  echo @echo off
  echo del "%%USERPROFILE%%\Desktop\%NAME%.lnk" 2^>nul
  echo cd /d "%%TEMP%%"
  echo rmdir /s /q "%DEST%"
  echo echo %NAME% removed.
)
if not "%ARIA_NO_SHORTCUT%"=="1" (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\%NAME%.lnk'); $s.TargetPath='%DEST%\run.bat'; $s.WorkingDirectory='%DEST%'; $s.Save()"
)
echo %MSG% > "%DEST%\install_result.txt"
if not defined ARIA_INSTALL_DIR powershell -NoProfile -ExecutionPolicy Bypass -Command "Add-Type -AssemblyName PresentationFramework; [void][System.Windows.MessageBox]::Show('%MSG% To remove it later run uninstall.bat in %DEST%','%NAME% Setup')"
exit /b 0
"""

SED = """[Version]
Class=IEXPRESS
SEDVersion=3
[Options]
PackagePurpose=InstallApp
ShowInstallProgramWindow=0
HideExtractAnimation=1
UseLongFileName=1
InsideCompressed=0
CAB_FixedSize=0
CAB_ResvCodeSigning=0
RebootMode=N
InstallPrompt=
DisplayLicense=
FinishMessage=
TargetName={target}
FriendlyName={name} Setup
AppLaunched=cmd /c install.bat
PostInstallCmd=<None>
AdminQuietInstCmd=
UserQuietInstCmd=
SourceFiles=SourceFiles
[Strings]
FILE0="install.bat"
FILE1="payload.zip"
[SourceFiles]
SourceFiles0={srcdir}\\
[SourceFiles0]
%FILE0%=
%FILE1%=
"""


def make_setup_exe(folder, name, out_dir):
    """Returns (path_or_None, note). Never raises."""
    try:
        folder = os.path.abspath(folder); out_dir = os.path.abspath(out_dir)
        if os.name != "nt":
            return None, "Setup.exe is only built on Windows (IExpress)."
        iexpress = shutil.which("iexpress") or os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32", "iexpress.exe")
        if not os.path.exists(iexpress):
            return None, "IExpress was not found on this PC."
        work = tempfile.mkdtemp(prefix="aria_setup_")
        payload = os.path.join(work, "payload.zip")
        with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as z:
            for root, _, names in os.walk(folder):
                for n in names:
                    full = os.path.join(root, n)
                    z.write(full, os.path.relpath(full, folder))
        with open(os.path.join(work, "install.bat"), "w", encoding="utf-8", newline="\r\n") as f:
            f.write(INSTALL_BAT.replace("__NAME__", name))
        target = os.path.join(out_dir, f"{name}_setup.exe")
        if os.path.exists(target):
            os.remove(target)
        sed = os.path.join(work, f"{name}.sed")
        with open(sed, "w", encoding="ascii", newline="\r\n") as f:
            f.write(SED.format(target=target, name=name, srcdir=work))
        subprocess.run([iexpress, "/N", "/Q", sed], cwd=work, timeout=120,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):                       # IExpress can return before the exe is flushed
            if os.path.exists(target) and os.path.getsize(target) > 1000:
                time.sleep(1); break
            time.sleep(1)
        if os.path.exists(target) and os.path.getsize(target) > 1000:
            return target, "ok"
        return None, "IExpress did not produce a setup file."
    except Exception as e:
        return None, f"Installer step failed: {e}"
