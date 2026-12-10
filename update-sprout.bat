@echo off
rem Double-click to update Sprout to the latest version. Your own files are never touched.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0update.ps1"
pause
