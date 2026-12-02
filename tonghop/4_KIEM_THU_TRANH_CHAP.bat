@echo off
chcp 65001 >nul
title [KIEM THU] Kich Ban Tranh Chap Mang Da Luong (TCP Socket Port 9000)
echo ======================================================================
echo    KIEM THU TRANH CHAP 20 LUONG CLIENT QUA PURE TCP SOCKET (:9000)
echo ======================================================================
cd /d "%~dp0"
netstat -ano | findstr ":9000 " | findstr "LISTENING" >nul
if not %errorlevel%==0 (
    echo [CANH BAO] Chua thay May chu TCP Socket lang nghe tren cong 9000!
    echo Hay chay 'run_server.bat' hoac '0_MO_DEMO_BAO_CAO.bat' truoc khi chay Stress Test.
    pause
    exit /b 1
)
python tests/stress_test_concurrency.py
pause
