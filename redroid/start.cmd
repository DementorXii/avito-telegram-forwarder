@echo off
cd /d "%~dp0"
ssh -t avito-host "cd ~/avito-telegram-forwarder/redroid && sudo bash setup.sh"
if errorlevel 1 goto end
call "%~dp0screen.cmd"
exit /b %errorlevel%
:end
pause
