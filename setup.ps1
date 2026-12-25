Set-Location $PSScriptRoot
Write-Host "Echo setup shuru..." -ForegroundColor Cyan

# purana chalta Echo band
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like "*run_echo.py*" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

# python
$py = $null
foreach ($c in @("py -3", "python")) { try { & cmd /c "$c --version" 2>$null | Out-Null; if ($LASTEXITCODE -eq 0) { $py = $c; break } } catch {} }
if (-not $py) { Write-Host "Python nahi mila. python.org se install karo (Add to PATH tick karke)." -ForegroundColor Red; exit 1 }

if (-not (Test-Path ".venv\Scripts\python.exe")) { & cmd /c "$py -m venv .venv" }
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { Write-Host "Install fail hua. Upar ke error ki photo bhejo." -ForegroundColor Red; exit 1 }

& .\.venv\Scripts\python.exe -c "from echo_app.config import Config; from echo_app.speaker import SpeakerGate; SpeakerGate(Config.load()).ensure_model()"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }

# shortcuts: login par apne aap (bina window), aur Desktop par (Ctrl+Alt+E = Echo window)
$pyw = Join-Path $PSScriptRoot ".venv\Scripts\pythonw.exe"
$shell = New-Object -ComObject WScript.Shell
$startup = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Startup")) "Echo.lnk"))
$startup.TargetPath = $pyw; $startup.Arguments = "run_echo.py --background"; $startup.WorkingDirectory = $PSScriptRoot; $startup.WindowStyle = 7; $startup.Save()
$desk = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "Echo.lnk"))
$desk.TargetPath = $pyw; $desk.Arguments = "run_echo.py --show"; $desk.WorkingDirectory = $PSScriptRoot; $desk.Hotkey = "CTRL+ALT+E"; $desk.Save()

Write-Host "Ho gaya. Ab .env me keys daalo (Notepad khulega), save karke band karo." -ForegroundColor Green
Start-Process notepad .env -Wait
Start-Process $pyw -ArgumentList "run_echo.py --show" -WorkingDirectory $PSScriptRoot
