@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul

for %%I in ("%~dp0..") do set "ROOT_DIR=%%~fI"
set "BACKEND_DIR=%ROOT_DIR%\backend"
set "FRONTEND_DIR=%ROOT_DIR%\frontend"
set "LOG_DIR=%ROOT_DIR%\.logs"
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

if not exist "%FRONTEND_DIR%\dist\index.html" (
    echo === 构建前端生产静态包 ^(frontend\dist^) ===
    pushd "%FRONTEND_DIR%"
    call npm run build
    if errorlevel 1 (
        popd
        echo 错误: 前端构建失败，请先运行 python scripts\setup.py --install --china-mirror
        pause
        exit /b 1
    )
    popd
)

set "BACKEND_PYTHON=%BACKEND_DIR%\.venv\Scripts\python.exe"
if not exist "%BACKEND_PYTHON%" (
    where python >nul 2>&1
    if errorlevel 1 (
        echo 错误: 未找到 Python 环境，请先安装 Python 3.10+ 并运行 python scripts\setup.py --install --china-mirror
        pause
        exit /b 1
    )
    set "BACKEND_PYTHON=python"
)

echo.
echo === 启动 BlackLive 统一服务 ^(:5180 ^& :8080^) ===
echo 工作台地址: http://127.0.0.1:5180
echo 同源备用页: http://127.0.0.1:8080
echo 按 Ctrl+C 停止服务
echo.

pushd "%BACKEND_DIR%"
"%BACKEND_PYTHON%" main.py
set "EXIT_CODE=%errorlevel%"
popd

if not "%EXIT_CODE%"=="0" (
    echo.
    echo 服务异常退出 ^(Exit Code: %EXIT_CODE%^)，请检查端口 8080/5180 占用或运行 python scripts\setup.py --check
    pause
    exit /b %EXIT_CODE%
)
endlocal
