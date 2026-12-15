$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) {
    throw "Virtual environment not found at $Py"
}

Write-Host "==> 1. Preparing logo and sound assets..."
& $Py (Join-Path $Root "scripts\prepare_assets.py")

Write-Host "==> 2. Running automated test suite..."
& $Py -m pytest -q

Write-Host "==> 3. Building standalone Windows app with PyInstaller..."
& $Py -m PyInstaller --noconfirm --clean (Join-Path $Root "nabd.spec")

Write-Host "==> 4. Building Windows installer with Inno Setup..."
$IsccCandidates = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe"
)
$Iscc = $IsccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($Iscc) {
    & $Iscc (Join-Path $Root "installer.iss")
    Write-Host "==> Installer built successfully in dist\installer\"
} else {
    Write-Warning "Inno Setup (ISCC.exe) not found. Standalone app is ready in dist\Nabd\Nabd.exe"
}
