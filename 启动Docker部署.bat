@echo off
chcp 65001 >nul
setlocal
title 启动录取模拟系统（Docker）

cd /d "%~dp0deploy"

where docker >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 docker，请先安装并启动 Docker Desktop。
    pause
    exit /b 1
)

docker info >nul 2>&1
if errorlevel 1 (
    echo [错误] Docker 未运行，请先打开 Docker Desktop，等待启动完成后再试。
    pause
    exit /b 1
)

echo 正在构建并启动容器（首次或代码变更后可能需要几分钟）...
docker compose up -d --build
if errorlevel 1 (
    echo [错误] 启动失败，请查看上方输出，或执行 docker compose logs 排查。
    pause
    exit /b 1
)

echo.
echo 正在等待后端健康检查通过...
set /a tries=0
:wait_ready
docker inspect -f "{{.State.Health.Status}}" zk-sim-backend 2>nul | findstr /i "healthy" >nul
if not errorlevel 1 goto ready
set /a tries+=1
if %tries% GEQ 45 goto start_ui
timeout /t 2 /nobreak >nul
goto wait_ready

:ready
echo 后端已就绪。
:start_ui
start "" "http://localhost:8080"
echo.
echo 系统入口：http://localhost:8080
echo 后端接口：http://127.0.0.1:8001/api/health
echo 停止系统：双击 停止Docker部署.bat
echo.
pause
endlocal