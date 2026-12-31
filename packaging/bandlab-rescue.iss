[Setup]
AppName=BandLab Rescue
AppVersion=0.2.0.5
DefaultDirName={autopf}\BandLab Rescue
DefaultGroupName=BandLab Rescue
OutputDir=..\dist\installer
OutputBaseFilename=BandLab-Rescue-Setup
Compression=lzma
SolidCompression=yes
[Files]
Source: "..\dist\BandLab Rescue\*"; DestDir: "{app}"; Flags: recursesubdirs
[Icons]
Name: "{group}\BandLab Rescue"; Filename: "{app}\BandLab Rescue.exe"
Name: "{autodesktop}\BandLab Rescue"; Filename: "{app}\BandLab Rescue.exe"
[Run]
Filename: "{app}\BandLab Rescue.exe"; Description: "Launch BandLab Rescue"; Flags: nowait postinstall skipifsilent
