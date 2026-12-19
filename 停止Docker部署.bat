@echo off
chcp 65001 >nul
setlocal
title 停止录取模拟系统（Docker）

cd /d "%~dp0deploy"

where docker >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 docker。
    pause
    exit /b 1
)

echo 正在停止并移除容器...
docker compose down
if errorlevel 1 (
    echo [错误] 停止失败，请查看上方输出。
    pause
    exit /b 1
)

echo.
echo 已停止。data 目录中的数据不会被删除。
echo.
pause
endlocal