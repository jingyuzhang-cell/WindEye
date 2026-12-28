@echo off
cd /d "%~dp0"
set HOST=0.0.0.0
set PORT=8001
call "C:\Program Files\nodejs\npm.cmd" run start:dev >> dev_out.log 2>&1
