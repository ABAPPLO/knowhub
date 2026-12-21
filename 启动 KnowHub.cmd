@echo off
setlocal
cd /d "%~dp0"
python knowhub_mvp/launch.py
if errorlevel 1 pause
