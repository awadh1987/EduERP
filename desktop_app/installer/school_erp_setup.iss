; ==============================================================================
; School Education Cloud (school-erp-saas) — Inno Setup Script for White-Label Windows Desktop (.exe)
; ==============================================================================
; Produces a per-school signed Windows installer:
;   SchoolEducationCloud-<FlavorSlug>-<AppVersion>-Setup.exe
; Invoked by desktop_app/scripts/build_windows_exe.ps1 with /D overrides.
; ==============================================================================

#ifndef FlavorSlug
  #define FlavorSlug "future_academy_ye"
#endif
#ifndef SchoolNameEn
  #define SchoolNameEn "School Education Cloud"
#endif
#ifndef ExeName
  #define ExeName "FutureModelAcademyERP.exe"
#endif
#ifndef AppVersion
  #define AppVersion "2.6.0"
#endif
#ifndef SourceBuildDir
  #define SourceBuildDir "..\build\windows\x64\runner\Release"
#endif
#ifndef OutputDistDir
  #define OutputDistDir "..\dist\future_academy_ye"
#endif

#ifndef SetupIconPath
  #define SetupIconPath "..\shell\assets\icon.ico"
#endif
#ifndef AppIdGuid
  #define AppIdGuid "8E2D4C9A-5B31-4E2A-9D4A-202600000001"
#endif

[Setup]
AppId={{{#AppIdGuid}}
AppName={#SchoolNameEn}
AppVersion={#AppVersion}
AppPublisher={#SchoolNameEn}
SetupIconFile={#SetupIconPath}
UninstallDisplayIcon={app}\{#ExeName}
DefaultDirName={localappdata}\SchoolERP\{#FlavorSlug}
DefaultGroupName={#SchoolNameEn}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDistDir}
OutputBaseFilename=SchoolERP-{#FlavorSlug}-{#AppVersion}-Setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"

[Files]
Source: "{#SourceBuildDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Dirs]
; Isolated per-user encrypted SQLCipher vault directory (restricted to installing user; no broad users-modify)
Name: "{localappdata}\SchoolERP\{#FlavorSlug}\vaults"

[Icons]
Name: "{group}\{#SchoolNameEn}"; Filename: "{app}\{#ExeName}"
Name: "{autodesktop}\{#SchoolNameEn}"; Filename: "{app}\{#ExeName}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Run]
Filename: "{app}\{#ExeName}"; Description: "{cm:LaunchProgram,{#SchoolNameEn}}"; Flags: nowait postinstall skipifsilent
