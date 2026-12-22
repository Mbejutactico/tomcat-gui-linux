; Instalador de Tomcat Control para Windows 10 y 11 (Inno Setup 6).
; No hace falta ser administrador: se instala para tu usuario (o para todos, si eliges eso al empezar).
; Lo arma windows\build.py:  ISCC /DMyVersion=2.3.0 windows\installer.iss

#ifndef MyVersion
  #define MyVersion "0.0.0"
#endif

[Setup]
AppId={{7C1E4F2B-9A3D-4E6B-8F51-2D7A9C3B6E40}
AppName=Tomcat Control
AppVersion={#MyVersion}
AppVerName=Tomcat Control {#MyVersion}
AppPublisher=Mbejutactico
AppPublisherURL=https://github.com/Mbejutactico/tomcat-gui-linux
AppSupportURL=https://github.com/Mbejutactico/tomcat-gui-linux/issues
DefaultDirName={autopf}\Tomcat Control
DefaultGroupName=Tomcat Control
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\dist
OutputBaseFilename=TomcatControl-{#MyVersion}-Setup
SetupIconFile=tomcat-control.ico
UninstallDisplayIcon={app}\TomcatControl.exe
UninstallDisplayName=Tomcat Control
LicenseFile=..\LICENSE
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
VersionInfoVersion={#MyVersion}
VersionInfoDescription=Instalador de Tomcat Control

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
es.AutoStart=Abrir Tomcat Control junto al reloj al iniciar Windows
en.AutoStart=Open Tomcat Control next to the clock when Windows starts
es.Other=Otras opciones:
en.Other=Other options:

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "{cm:AutoStart}"; GroupDescription: "{cm:Other}"; Flags: unchecked

[Files]
Source: "..\dist\TomcatControl\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Tomcat Control"; Filename: "{app}\TomcatControl.exe"
Name: "{autodesktop}\Tomcat Control"; Filename: "{app}\TomcatControl.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Tomcat Control"; ValueData: """{app}\TomcatControl.exe"" --tray"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\TomcatControl.exe"; Description: "{cm:LaunchProgram,Tomcat Control}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; quita los «iniciar Tomcat al entrar a Windows» que se hayan activado desde la app (no toca ningún Tomcat)
Filename: "{app}\tomcat-control.exe"; Parameters: "--limpiar-inicio"; Flags: runhidden waituntilterminated; RunOnceId: "LimpiarInicio"
