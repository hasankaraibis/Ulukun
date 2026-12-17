# Makes dist\Ulukun-Setup-<version>.exe. Needs Python 3.13 and Inno Setup 6.
#   powershell -ExecutionPolicy Bypass -File build\build.ps1 [-Work <folder for temporary files>] [-Python <python.exe>]
param([string]$Work = "$PSScriptRoot\..\.work", [string]$Python = "")
$ErrorActionPreference = "Stop"
$root = (Resolve-Path "$PSScriptRoot\..").Path
New-Item -ItemType Directory -Force $Work | Out-Null
$Work = (Resolve-Path $Work).Path

function Invoke-Step([string]$what, [scriptblock]$run) {
    Write-Host "== $what"
    & $run
    if ($LASTEXITCODE -ne 0) { throw "$what failed (exit code $LASTEXITCODE)" }
}

if (-not $Python) {
    $Python = "$Work\venv\Scripts\python.exe"
    if (-not (Test-Path $Python)) { Invoke-Step "Create environment" { python -m venv "$Work\venv" } }
    Invoke-Step "Install packages" { & $Python -m pip install -q -r "$root\requirements.txt" "pyinstaller==6.22.3" }
}
$version = (Select-String -Path "$root\ulukun\__init__.py" -Pattern '__version__ = "([\d.]+)"').Matches[0].Groups[1].Value

Invoke-Step "Package the app" {
    & $Python -m PyInstaller --noconfirm --log-level ERROR --distpath "$Work\dist" --workpath "$Work\work" "$root\build\ulukun.spec"
}
$check = Start-Process "$Work\dist\Ulukun\Ulukun.exe" -ArgumentList "--check" -Wait -PassThru
if ($check.ExitCode -ne 0) {
    Get-Content "$env:USERPROFILE\.ulukun\ulukun.log" -Tail 30
    throw "The packaged app is incomplete"
}
$said = & "$Work\dist\Ulukun\ulukun-cli.exe" --version
if ($said -ne "Ulukun $version") { throw "The packaged command doesn't work: $said" }
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 not found: https://jrsoftware.org/isinfo.php" }
Invoke-Step "Make the installer" {
    & $iscc /Qp "/DAppVersion=$version" "/DSourceDir=$Work\dist\Ulukun" "/DOutDir=$root\dist" "$root\build\ulukun.iss"
}
Get-Item "$root\dist\Ulukun-Setup-$version.exe" | ForEach-Object { "{0}  {1:N0} MB" -f $_.FullName, ($_.Length / 1MB) }
