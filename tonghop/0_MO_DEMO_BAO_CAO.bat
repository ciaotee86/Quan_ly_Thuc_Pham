@echo off
chcp 65001 >nul
title [DEMO BAO CAO] Khoi Dong He Thong Pure TCP Socket FEFO (:9000)
echo ======================================================================
echo   KHOI DONG NHANH DEMO BAO CAO - NHOM THAY BUA MAO SON
echo   Pure Python TCP Socket (:9000) + UDP Discovery (:9001) + SQLite 3NF
echo   Concept A UI (pywebview local, ZERO HTTP :8080 / ZERO Render)
echo ======================================================================
cd /d "%~dp0"

netstat -ano | findstr ":9000 " | findstr "LISTENING" >nul
if %errorlevel%==0 goto SERVER_ALREADY_RUNNING

echo [1/3] Dang bat May chu TCP Socket Server (Port 9000 + UDP 9001)...
start "[MAY CHU] TCP Socket Server - Port 9000 & UDP 9001" cmd /k "run_server.bat"

echo [2/3] Dang cho cong TCP 9000 san sang...
powershell -NoProfile -Command "for ($i=0; $i -lt 25; $i++) { try { $c = New-Object Net.Sockets.TcpClient('127.0.0.1', 9000); $c.Close(); exit 0 } catch { Start-Sleep -Milliseconds 200 } }; exit 1"
if not %errorlevel%==0 (
    echo [CANH BAO] Chua thay cong TCP 9000 mo kip. Hay kiem tra cua so May chu TCP!
    pause
    exit /b 1
)
goto OPEN_DESKTOP_UIS

:SERVER_ALREADY_RUNNING
echo [1/3] May chu TCP cong 9000 dang chay san - khong mo trung cua so.
echo [2/3] Cong TCP 9000 da san sang.

:OPEN_DESKTOP_UIS
echo [3/3] Dang mo Giao dien Concept A (Server Control + Admin App + Desktop Client)...
where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw desktop-exe/server_desktop_app.py
    start "" pythonw desktop-exe/admin_desktop_app.py
    start "" pythonw desktop-exe/client_desktop_app.py
) else (
    start "[SERVER UI] Concept A" /min python desktop-exe/server_desktop_app.py
    start "[ADMIN APP] Concept A" /min python desktop-exe/admin_desktop_app.py
    start "[CLIENT UI] Concept A" /min python desktop-exe/client_desktop_app.py
)

echo.
echo ======================================================================
echo   HE THONG PURE TCP SOCKET (:9000) DA SAN SANG!
echo   - Cua so lenh Server (fefo-server^>): Quan sat log & go lenh truc tiep
echo   - Server Control UI (Concept A)    : Ket noi 127.0.0.1:9000 (Socket)
echo   - Admin App (Quan tri Client)      : Tu dong do UDP :9001 -^> TCP :9000 (PIN: 4829)
echo   - Desktop Client UI (Concept A)    : Tu dong do UDP :9001 -^> TCP :9000
echo   - Bat goi tin Wireshark            : loc  tcp.port == 9000
echo   - Neu dien thoai / may LAN khong ket noi duoc, chay quyen Admin file:
echo     MO_FIREWALL_LAN_9000.bat
echo   - Chay Console Client TCP (:9000)  : 2_CHAY_CLIENT_CONSOLE.bat
echo   - Demo Stress Test 20 luong (:9000): 4_KIEM_THU_TRANH_CHAP.bat
echo   - Dung toan bo va don dep          : 9_DUNG_VA_DON_DEP_HE_THONG.bat
echo ======================================================================
pause
