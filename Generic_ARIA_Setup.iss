; GENERIC ARIA SETUP - Inno Setup script. Packs ONLY the cleaned copy in the ARIA_Generic folder next to this file.
; Open in Inno Setup and press Build > Compile (Ctrl+F9). NOT F9 (F9 would compile and then RUN the installer here).
; Output: Generic_ARIA_Setup.exe in this folder. No personal data is in ARIA_Generic (see BUILD_REPORT.txt).

#define AppName "ARIA"
#define AppVer  "7"

[Setup]
AppId={{B2D7F0A4-6C1E-4B7A-8E55-2F9A3C4D5E61}
AppName={#AppName}
AppVersion={#AppVer}
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DefaultDirName={autopf}\ARIA
DisableProgramGroupPage=yes
OutputDir={#SourcePath}
OutputBaseFilename=Generic_ARIA_Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayName={#AppName}

[Files]
Source: "{#SourcePath}\ARIA_Generic\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Dirs]
Name: "{app}\sessions"
Name: "{app}\logs"
Name: "{app}\projects"
Name: "{app}\downloads"
Name: "{app}\assets\anim_cache"

[Icons]
Name: "{autodesktop}\ARIA"; Filename: "{app}\ARIA_Start.bat"; WorkingDir: "{app}"
Name: "{autoprograms}\ARIA"; Filename: "{app}\ARIA_Start.bat"; WorkingDir: "{app}"

[Run]
Filename: "{app}\ARIA_first_run.bat"; WorkingDir: "{app}"; StatusMsg: "Setting ARIA up for this PC..."; Flags: waituntilterminated
Filename: "{app}\ARIA_Start.bat"; WorkingDir: "{app}"; Description: "Start ARIA now"; Flags: postinstall nowait skipifsilent unchecked
