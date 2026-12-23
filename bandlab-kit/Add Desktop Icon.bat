@echo off
title Add Desktop Icon
rem Puts a BandLab Kit Maker shortcut on the desktop. Run it again if this folder moves.
set "KIT_DIR=%~dp0"
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $d=$env:KIT_DIR; $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'BandLab Kit Maker.lnk')); $s.TargetPath=$env:ComSpec; $s.Arguments='/c \"\"'+$d+'Start BandLab Kit Maker.bat\"\"'; $s.WorkingDirectory=$d; $s.IconLocation=$d+'web\icon.ico,0'; $s.Description='Split a beat into a BandLab kit, or turn a kit back into a song'; $s.Save()"
if errorlevel 1 (
  echo The shortcut couldn't be made. The reason is above.
  pause
  exit /b 1
)
echo Done. BandLab Kit Maker is on your desktop.
timeout /t 4 >nul
