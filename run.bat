@echo off
cd /d "%~dp0"
python -m staff_connect
if errorlevel 1 pause
