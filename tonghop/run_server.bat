@echo off
chcp 65001 >nul
title May Chu TCP Socket Quan Ly Thuc Pham - Port 9000 ^& UDP 9001
echo ======================================================================
echo    KHOI DONG MAY CHU PURE PYTHON TCP SOCKET (PORT 9000 + UDP 9001)
echo    Giao thuc: 14-byte FEFO Binary Frame + JSON UTF-8 (Zero HTTP)
echo    Lenh tuong tac: help, status, clients, packets, hex, pause, resume
echo ======================================================================
cd /d "%~dp0"
python server/tcp_socket_server.py
pause
