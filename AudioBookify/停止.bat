@echo off
title 停止音频说书
cd /d "%~dp0"
set PORT=8010
if exist "runtime\端口.txt" set /p PORT=<"runtime\端口.txt"
set FOUND=0
for /f "tokens=5" %%a in ('netstat -ano ^| findstr /C:":%PORT% " ^| findstr "LISTENING"') do (
  taskkill /PID %%a /F >nul 2>&1
  set FOUND=1
)
if "%FOUND%"=="1" (
  echo 服务已停止。
) else (
  echo 服务本来就没有在运行。
)
timeout /t 2 /nobreak >nul
exit
