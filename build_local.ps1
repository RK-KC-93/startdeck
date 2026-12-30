$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RootDir

Write-Host "=== 1. Stopping running StartDeck processes ==="
Get-CimInstance Win32_Process | Where-Object {
    $_.CommandLine -match 'deck_tray\.py|deck\.py' -or $_.Name -match '^(StartDeck|audio_helper|sensor_helper)\.exe$'
} | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
}

Write-Host "=== 2. Python syntax check & icon generation ==="
python -m py_compile version.py updater.py deck.py editor_ui.py deck_tray.py
if ($LASTEXITCODE -ne 0) { throw "py_compile failed" }
python -c "import version; print('VER:', version.VERSION, version.CHANNEL)"
python -c "from PIL import Image, ImageDraw; img = Image.new('RGBA', (64,64), (15,23,42,255)); d = ImageDraw.Draw(img); [d.rounded_rectangle([c,r,c+12,r+12], radius=3, fill=(56,189,248,255)) for r in (10,26,42) for c in (10,26,42)]; img.save('startdeck.ico', format='ICO', sizes=[(64,64),(32,32),(16,16)])"

Write-Host "=== 3. Compiling C# helpers ==="
$csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
& $csc /nologo /optimize+ /out:libs\audio_helper.exe audio_helper.cs
if ($LASTEXITCODE -ne 0) { throw "audio_helper.cs compile failed" }
$refs = Get-ChildItem libs\*.dll | ForEach-Object { "/reference:$($_.FullName)" }
& $csc /nologo /optimize+ $refs /out:libs\sensor_helper.exe sensor_helper.cs
if ($LASTEXITCODE -ne 0) { throw "sensor_helper.cs compile failed" }

Write-Host "=== 4. Building Android companion APK ==="
powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $RootDir "android\build_apk.ps1")
if ($LASTEXITCODE -ne 0) { throw "build_apk.ps1 failed" }

Write-Host "=== 5. Building StartDeck.exe ==="
python -m PyInstaller --noconfirm --onedir --windowed --name StartDeck --icon startdeck.ico `
    --hidden-import winrt.windows.media.control `
    --hidden-import winrt.windows.storage.streams `
    --hidden-import pystray._win32 `
    deck_tray.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

Copy-Item libs -Destination dist\StartDeck\libs -Recurse -Force
Copy-Item LICENSE, README.md -Destination dist\StartDeck\ -Force

Write-Host ""
Write-Host "Local CI/CD build complete!"
Write-Host "  EXE: $RootDir\dist\StartDeck\StartDeck.exe"
Write-Host "  APK: $RootDir\dist\StartDeck\libs\StartDeck.apk"
