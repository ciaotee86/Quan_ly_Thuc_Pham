@echo off
chcp 65001 >nul
title [DON DEP] Dung May Chu TCP 9000 & Client Dang Chay - Quan Ly Thuc Pham FEFO
echo ======================================================================
echo   DUNG VA DON DEP TOAN BO TIEN TRINH LIEN QUAN DEN DU AN (SAFE CLEAN)
echo ======================================================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference = 'SilentlyContinue';" ^
  "$killed = 0;" ^
  "Write-Output '[1/4] Kiem tra cac cong TCP 9000, 8080, 5173, 5174 va UDP 9001...';" ^
  "foreach ($port in @(9000, 8080, 5173, 5174)) {" ^
  "  $conns = Get-NetTCPConnection -LocalPort $port -State Listen;" ^
  "  foreach ($c in $conns) {" ^
  "    if ($c.OwningProcess -gt 4) {" ^
  "      $p = Get-Process -Id $c.OwningProcess;" ^
  "      Write-Output ('  -> Dung PID ' + $c.OwningProcess + ' (' + $p.ProcessName + ') dang giu TCP cong ' + $port);" ^
  "      Stop-Process -Id $c.OwningProcess -Force;" ^
  "      $killed++;" ^
  "    }" ^
  "  }" ^
  "}" ^
  "$udpConns = Get-NetUDPEndpoint -LocalPort 9001;" ^
  "foreach ($u in $udpConns) {" ^
  "  if ($u.OwningProcess -gt 4) {" ^
  "    $p = Get-Process -Id $u.OwningProcess;" ^
  "    Write-Output ('  -> Dung PID ' + $u.OwningProcess + ' (' + $p.ProcessName + ') dang giu UDP cong 9001');" ^
  "    Stop-Process -Id $u.OwningProcess -Force;" ^
  "    $killed++;" ^
  "  }" ^
  "}" ^
  "Write-Output '[2/4] Kiem tra tien trinh Python/Node cua du an Quan_ly_Thuc_Pham...';" ^
  "$patterns = @('tcp_socket_server.py', 'tcp_server.py', 'tcp_client.py', 'server_desktop_app.py', 'client_desktop_app.py', 'stress_test_concurrency.py', 'giaodiendukien');" ^
  "$procs = Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine };" ^
  "foreach ($pr in $procs) {" ^
  "  if ($pr.Name -match '^(python|pythonw|py|node|cmd)\.exe$') {" ^
  "    foreach ($pat in $patterns) {" ^
  "      if ($pr.CommandLine -like ('*' + $pat + '*')) {" ^
  "        Write-Output ('  -> Dung PID ' + $pr.ProcessId + ' (' + $pr.Name + '): ' + $pat);" ^
  "        Stop-Process -Id $pr.ProcessId -Force;" ^
  "        $killed++;" ^
  "        break;" ^
  "      }" ^
  "    }" ^
  "  }" ^
  "}" ^
  "Write-Output '[3/4] Dong cua so CMD mo tu cac file .bat cua du an...';" ^
  "$titleKeywords = @('[MAY CHU]', '[MAY KHACH]', '[KIEM THU]', '[SERVER UI]', '[CLIENT UI]', '[UNIT TEST]', '[DEMO BAO CAO]', 'May Chu TCP Socket');" ^
  "Get-Process cmd | Where-Object { $_.Id -ne $PID -and $_.MainWindowTitle } | ForEach-Object {" ^
  "  foreach ($kw in $titleKeywords) {" ^
  "    if ($_.MainWindowTitle -like ('*' + $kw + '*')) {" ^
  "      Write-Output ('  -> Dong cua so: ' + $_.MainWindowTitle);" ^
  "      Stop-Process -Id $_.Id -Force;" ^
  "      $killed++;" ^
  "      break;" ^
  "    }" ^
  "  }" ^
  "};" ^
  "Write-Output '[4/4] Don file cache tam (__pycache__, .wal, .shm)...';" ^
  "$root = (Get-Location).Path;" ^
  "Get-ChildItem -Path $root -Directory -Recurse -Filter '__pycache__' | Where-Object { $_.FullName -notlike '*node_modules*' } | Remove-Item -Recurse -Force;" ^
  "foreach ($tmp in @('database\food_management.db-wal', 'database\food_management.db-shm')) {" ^
  "  if (Test-Path $tmp) { Remove-Item -Force $tmp }" ^
  "}" ^
  "Start-Sleep -Milliseconds 400;" ^
  "$still9000 = Get-NetTCPConnection -LocalPort 9000 -State Listen;" ^
  "$still8080 = Get-NetTCPConnection -LocalPort 8080 -State Listen;" ^
  "Write-Output '';" ^
  "if (-not $still9000 -and -not $still8080) {" ^
  "  Write-Output ('>>> HOAN TAT! Da dong ' + $killed + ' tien trinh. Cong TCP 9000 & UDP 9001 da sach se 100%%!');" ^
  "} else {" ^
  "  Write-Output '>>> CANH BAO: Cong 9000 hoac 8080 van dang bi giu boi tien trinh khac (thu chay quyen Admin).';" ^
  "}"

echo.
echo ======================================================================
echo   Ban co the mo lai 0_MO_DEMO_BAO_CAO.bat bat cu luc nao.
echo ======================================================================
pause
