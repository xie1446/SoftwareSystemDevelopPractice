@echo off
chcp 65001 >nul
setlocal
title 启动录取模拟系统（本地）

cd /d "%~dp0"

set "PY=.venv\Scripts\python.exe"
set "PORT=8000"
if not "%~1"=="" set "PORT=%~1"

if not exist "%PY%" (
    echo [信息] 未找到 .venv，正在创建虚拟环境...
    where python >nul 2>&1
    if errorlevel 1 (
        echo [错误] 未找到 Python，请先安装 Python 3.12 并加入 PATH。
        pause
        exit /b 1
    )
    python -m venv .venv
    if errorlevel 1 (
        echo [错误] 创建虚拟环境失败。
        pause
        exit /b 1
    )
)

"%PY%" -c "import fastapi, uvicorn, pydantic, multipart" >nul 2>&1
if errorlevel 1 (
    echo [信息] 正在安装后端依赖...
    "%PY%" -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r backend\requirements.txt
    if errorlevel 1 (
        echo [信息] 镜像源安装失败，尝试默认源...
        "%PY%" -m pip install -r backend\requirements.txt
        if errorlevel 1 (
            echo [错误] 依赖安装失败，请检查网络后重试。
            pause
            exit /b 1
        )
    )
)

if not exist "data\zk_sim.db" (
    echo [信息] 未找到运行库，正在初始化并导入样例数据...
    "%PY%" scripts\init_db.py
    if errorlevel 1 (
        echo [错误] 初始化数据库失败。
        pause
        exit /b 1
    )
    "%PY%" scripts\seed.py
    if errorlevel 1 (
        echo [错误] 导入样例数据失败。
        pause
        exit /b 1
    )
)

if not exist "frontend\dist\index.html" (
    echo [信息] 未找到前端构建产物，正在构建前端...
    where npm >nul 2>&1
    if errorlevel 1 (
        echo [错误] 未找到 frontend\dist 且未安装 npm。
        echo 请安装 Node.js 后重试，或访问 http://127.0.0.1:%PORT%/api/docs。
        pause
        exit /b 1
    )
    pushd frontend
    call npm install
    if errorlevel 1 (
        popd
        echo [错误] 前端依赖安装失败。
        pause
        exit /b 1
    )
    call npm run build
    if errorlevel 1 (
        popd
        echo [错误] 前端构建失败。
        pause
        exit /b 1
    )
    popd
)

set "PYTHONUTF8=1"
set "PYTHONUNBUFFERED=1"

echo.
echo 系统入口：http://127.0.0.1:%PORT%
echo 接口文档：http://127.0.0.1:%PORT%/api/docs
echo 按 Ctrl+C 或关闭本窗口即可停止。
echo.

if not "%ZK_NO_BROWSER%"=="1" (
    start "" /b powershell -NoProfile -ExecutionPolicy Bypass -Command "$u='http://127.0.0.1:%PORT%/api/health'; for($i=0;$i -lt 60;$i++){ try { if((Invoke-WebRequest -UseBasicParsing -Uri $u -TimeoutSec 2).StatusCode -eq 200){ Start-Process 'http://127.0.0.1:%PORT%'; break } } catch {}; Start-Sleep -Milliseconds 500 }"
)

"%PY%" -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port %PORT%

if errorlevel 1 (
    echo.
    echo [错误] 本地服务启动失败或异常退出。
    pause
)
endlocal