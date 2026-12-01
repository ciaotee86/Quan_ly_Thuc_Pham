@echo off
chcp 65001 >nul
title [DEMO BAO CAO] Khoi Dong He Thong Quan Ly Thuc Pham FEFO
echo ======================================================================
echo   KHOI DONG NHANH DEMO BAO CAO - NHOM THAY BUA MAO SON
echo   Giao dien moi cua Thinh (Desktop + Mobile) + Python TCP + SQLite 3NF
echo ======================================================================
cd /d "%~dp0"

netstat -ano | findstr ":8080 " | findstr "LISTENING" >nul
if %errorlevel%==0 goto SERVER_ALREADY_RUNNING

echo [1/2] Dang bat May chu TCP Socket Server trong cua so rieng...
start "[MAY CHU] TCP Socket Server - Port 8080" cmd /k "run_server.bat"

echo [2/2] Dang cho cong 8080 san sang...
powershell -NoProfile -Command "for ($i=0; $i -lt 25; $i++) { try { $c = New-Object Net.Sockets.TcpClient('127.0.0.1', 8080); $c.Close(); exit 0 } catch { Start-Sleep -Milliseconds 200 } }; exit 1"
if not %errorlevel%==0 (
    echo [CANH BAO] Chua thay cong 8080 mo kip. Hay kiem tra cua so May chu TCP!
    pause
    exit /b 1
)
goto OPEN_CLIENTS

:SERVER_ALREADY_RUNNING
echo [1/2] May chu TCP cong 8080 dang chay san - khong mo trung cua so.

:OPEN_CLIENTS
echo Mo Server Console (Giam sat TCP + Clients + QR): http://localhost:8080/server
start "" "http://localhost:8080/server"
echo Mo Web Client PC (Nguoi dung May tinh)         : http://localhost:8080/
start "" "http://localhost:8080/"
echo Mo Mobile Client (Dien thoai)                  : http://localhost:8080/mobile/
start "" "http://localhost:8080/mobile/"

echo.
echo ======================================================================
echo   DEMO DA SAN SANG (DA TACH RIENG SERVER VA CLIENT)!
echo   - Server Console (Quan tri TCP) : http://localhost:8080/server
echo   - Web Client PC (Nguoi dung)    : http://localhost:8080/
echo   - Mobile Client (Dien thoai)    : http://localhost:8080/mobile/
echo   - Ket noi dien thoai / may khac : Quet ma QR tren Server Console hoac Mobile
echo   - Neu dien thoai khong vao duoc LAN, chay quyen Admin file:
echo     MO_FIREWALL_LAN_8080.bat
echo   - Demo Console do RTT           : 2_CHAY_CLIENT_CONSOLE.bat
echo   - Demo Stress Test 20 luong     : 4_KIEM_THU_TRANH_CHAP.bat
echo   - Dung toan bo va don dep       : 9_DUNG_VA_DON_DEP_HE_THONG.bat
echo ======================================================================
pause
