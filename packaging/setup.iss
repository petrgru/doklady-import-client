; Inno Setup script for the Doklady Import connector.
; Build (after PyInstaller produced ..\dist\DokladyImport.exe):
;   ISCC.exe /DMyAppVersion=0.1.0 setup.iss

#ifndef MyAppVersion
  #define MyAppVersion "0.0.0-dev"
#endif

[Setup]
AppId={{7C4A17C9-3B4E-4C52-A00B-7B7D6B6A56C6}
AppName=Doklady Import
AppVersion={#MyAppVersion}
AppVerName=Doklady Import {#MyAppVersion}
DefaultDirName={autopf}\DokladyImport
DefaultGroupName=Doklady Import
DisableProgramGroupPage=yes
DisableWelcomePage=no
OutputDir=..\dist
OutputBaseFilename=DokladyImport-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\DokladyImport.exe
WizardStyle=modern

[Files]
Source: "..\dist\DokladyImport.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Doklady Import"; Filename: "{app}\DokladyImport.exe"

[Run]
Filename: "{app}\DokladyImport.exe"; Description: "{cm:LaunchProgram,Doklady Import}"; \
  Flags: nowait postinstall skipifsilent runascurrentuser

[UninstallRun]
; stop the tray app before removing the binary
Filename: "taskkill"; Parameters: "/IM DokladyImport.exe /F"; \
  RunOnceId: "KillConnector"; Flags: runhidden

[Code]
// Silent /SILENT upgrades must never block on the "Launch?" page.
