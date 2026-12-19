@echo off
cd /d "%~dp0"
py -3 screen.py
if errorlevel 1 pause
