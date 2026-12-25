@echo off
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*run_echo.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
echo Echo band.
