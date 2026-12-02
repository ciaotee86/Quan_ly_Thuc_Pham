@echo off
chcp 65001 >nul
title [FIREWALL LAN] Mo Cong TCP 9000 & UDP 9001 Cho Mang LAN
echo ======================================================================
echo   MO WINDOWS FIREWALL CHO TCP 9000 (FEFO FRAME) & UDP 9001 (DISCOVERY)
echo   Luu y: Nhap chuot phai chon "Run as administrator"
echo ======================================================================
netsh advfirewall firewall delete rule name="QuanLyThucPham_TCP_8080" >nul 2>&1
netsh advfirewall firewall delete rule name="QuanLyThucPham_TCP_9000" >nul 2>&1
netsh advfirewall firewall delete rule name="QuanLyThucPham_UDP_9001" >nul 2>&1

netsh advfirewall firewall add rule name="QuanLyThucPham_TCP_9000" dir=in action=allow protocol=TCP localport=9000
set "TCP_OK=%errorlevel%"
netsh advfirewall firewall add rule name="QuanLyThucPham_UDP_9001" dir=in action=allow protocol=UDP localport=9001
set "UDP_OK=%errorlevel%"

if "%TCP_OK%"=="0" if "%UDP_OK%"=="0" (
    echo.
    echo [THANH CONG] Da mo cong TCP 9000 va UDP 9001!
    echo Dien thoai Android & PC Client trong cung mang LAN co the tu dong tim thay Server.
    goto END
)
echo.
echo [CANH BAO] Vui long nhap chuot phai vao file nay va chon "Run as administrator"!
:END
pause
