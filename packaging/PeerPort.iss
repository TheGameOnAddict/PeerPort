#ifndef PeerPortVersion
  #error Pass /DPeerPortVersion=<version> when compiling.
#endif

[Setup]
AppId={{FCC25325-B79C-4182-BA43-35EE804028A5}
AppName=PeerPort
AppVersion={#PeerPortVersion}
AppPublisher=TheGameOnAddict
AppPublisherURL=https://github.com/TheGameOnAddict/PeerPort
AppUpdatesURL=https://github.com/TheGameOnAddict/PeerPort/releases/latest
DefaultDirName={localappdata}\Programs\PeerPort
DefaultGroupName=PeerPort
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\PeerPort.exe
SetupIconFile=PeerPort.ico
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=PeerPort-{#PeerPortVersion}-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Files]
Source: "..\dist\PeerPort-{#PeerPortVersion}.exe"; DestDir: "{app}"; DestName: "PeerPort.exe"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\PeerPort"; Filename: "{app}\PeerPort.exe"

[Run]
Filename: "{app}\PeerPort.exe"; Description: "Launch PeerPort"; Flags: nowait postinstall skipifsilent
