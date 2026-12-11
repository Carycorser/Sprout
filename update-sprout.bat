@echo off
rem Double-click to update Sprout to the latest version. Your own files are never touched.
rem Everything is inside one ( ) block so Windows reads it all before running: the update
rem may replace this very file, and that must not confuse it.
(
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\update.ps1"
  pause
  exit /b
)
