@echo off
chcp 65001 >nul
title [FIREWALL LAN] Mo Cong TCP 8080 Cho Dien Thoai Trong Mang LAN
echo ======================================================================
echo   MO QUY TAC WINDOWS FIREWALL CHO CONG TCP 8080 (CHI CAN CHAY 1 LAN)
echo   Luu y: Nhap chuot phai chon "Run as administrator"
echo ======================================================================
netsh advfirewall firewall delete rule name="QuanLyThucPham_TCP_8080" >nul 2>&1
netsh advfirewall firewall add rule name="QuanLyThucPham_TCP_8080" dir=in action=allow protocol=TCP localport=8080
if %errorlevel%==0 (
    echo.
    echo [THANH CONG] Da mo cong TCP 8080! Dien thoai cung Wi-Fi / Hotspot co the quet QR vao ngay.
) else (
    echo.
    echo [CANH BAO] Vui long nhap chuot phai vao file nay va chon "Run as administrator"!
)
pause
