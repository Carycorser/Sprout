@echo off
rem Restarts Sprout (for example after copying in an update) and opens it. Double-click to run.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\restart.ps1"
if errorlevel 1 pause
