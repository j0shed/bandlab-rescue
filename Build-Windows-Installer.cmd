@echo off
cd /d "%~dp0"
powershell -ExecutionPolicy Bypass -File packaging\Build-Windows-Installer.ps1
pause
