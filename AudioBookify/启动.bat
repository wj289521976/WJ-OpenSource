@echo off
title 音频说书
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo 还没有安装运行环境。请在项目目录里执行一次：
  echo   python -m venv .venv
  echo   .venv\Scripts\python -m pip install -r requirements.txt
  pause
  exit /b
)
set URLFILE=runtime\端口.txt
set PREV=
if exist "%URLFILE%" set /p PREV=<"%URLFILE%"
if defined PREV netstat -ano | findstr /C:":%PREV% " | findstr "LISTENING" >nul
if not errorlevel 1 if defined PREV (
  echo 服务已经在运行，直接打开网页 http://127.0.0.1:%PREV%
  start "" "http://127.0.0.1:%PREV%"
  timeout /t 2 /nobreak >nul
  exit
)
if exist "%URLFILE%" del "%URLFILE%" >nul 2>&1
start "" ".venv\Scripts\pythonw.exe" speakbook\serve.py
echo 服务正在后台启动，浏览器马上自动打开…本窗口几秒后自动关闭。
set URL=
set /a TRIES=0
:wait
if exist "%URLFILE%" set /p URL=<"%URLFILE%"
if defined URL goto open
set /a TRIES+=1
if %TRIES% geq 15 (
  echo 服务没能启动。请把这个问题告诉助手，日志在 runtime\服务日志.txt。
  pause
  exit /b
)
timeout /t 1 /nobreak >nul
goto wait
:open
start "" "http://127.0.0.1:%URL%"
exit
