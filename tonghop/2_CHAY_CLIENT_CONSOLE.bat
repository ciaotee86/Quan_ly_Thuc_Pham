@echo off
chcp 65001 >nul
title [MAY KHACH] Pure TCP Socket Client (Python Console - Port 9000)
echo ======================================================================
echo    KHOI CHAY PYTHON TCP SOCKET CLIENT (14B FEFO FRAME - PORT 9000)
echo ======================================================================
cd /d "%~dp0"
set "TARGET_HOST="
set /p "TARGET_HOST=Nhap IP LAN Server (Enter = 127.0.0.1, hoac go 'D' de tu dong do UDP :9001): "
if /i "%TARGET_HOST%"=="D" (
    python client/tcp_client.py --port 9000 --discover
) else if "%TARGET_HOST%"=="" (
    python client/tcp_client.py --port 9000
) else (
    python client/tcp_client.py --host "%TARGET_HOST%" --port 9000
)
pause
