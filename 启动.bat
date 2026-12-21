@echo off
title 保定红色足迹地图 - 启动
cd /d D:\redmap

echo ==========================================
echo   保定红色足迹地图  G11
echo ==========================================
echo.

echo [1/3] 检查数据库服务...
sc query MySQL80 | find "RUNNING" >nul
if errorlevel 1 (
    echo       MySQL 未运行，正在启动...
    net start MySQL80 >nul 2>&1
    if errorlevel 1 (
        echo.
        echo   [失败] MySQL 启动不了。请右键本文件 - 以管理员身份运行。
        echo.
        pause
        exit /b 1
    )
)
echo       MySQL80 正常

echo [2/3] 启动网站服务...
start "redmap 服务（关掉这个窗口网站就停了）" /min ".venv\Scripts\python.exe" app.py
echo       已启动，等待就绪...

echo [3/3] 打开浏览器...
timeout /t 5 /nobreak >nul
start "" http://127.0.0.1:5000

echo.
echo ==========================================
echo   网站地址： http://127.0.0.1:5000
echo   管理员：   admin / admin123
echo   普通用户： testuser / test123
echo ==========================================
echo.
echo   注意：任务栏里那个最小化的 "redmap 服务" 窗口
echo         就是网站进程，演示结束前不要关它。
echo.
pause
