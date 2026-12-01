@echo off
chcp 65001 >nul
title [UNIT TEST] Kiem Thu Kien Truc 4 Tang va Domain Models
echo ======================================================================
echo    CHAY BO KIEM THU TU DONG KIEN TRUC 4 TANG VA DOMAIN MODELS (17 TESTS)
echo ======================================================================
cd /d "%~dp0"
python -m unittest tests/test_architecture_and_models.py -v
pause
