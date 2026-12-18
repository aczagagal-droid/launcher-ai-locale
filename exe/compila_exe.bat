@echo off
rem Ricompila Launcher.exe (serve solo se modifichi Launcher.cs o l'icona)
cd /d "%~dp0"
"%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /optimize+ ^
  /win32icon:..\launcher.ico /out:..\Launcher.exe /reference:System.Windows.Forms.dll Launcher.cs
if errorlevel 1 (echo. & echo Compilazione NON riuscita. & pause) else (echo Creato ..\Launcher.exe)
