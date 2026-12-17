# Installs (or updates) Ulukun:
#   irm https://raw.githubusercontent.com/hasankaraibis/Ulukun/main/install.ps1 | iex
#
# What it does: downloads the newest installer from this project's GitHub releases, checks it against the checksum
# GitHub lists for it, installs it for the current user (no administrator rights) and starts Ulukun.
# It doesn't touch Claude's settings. For that, run the command it prints at the end.
& {
    param([string]$Api, [string]$Dir, [switch]$NoStart)      # only used for testing this script
    $ErrorActionPreference = "Stop"
    $ProgressPreference = "SilentlyContinue"                 # downloads are very slow with the progress bar
    if (-not $Api) { $Api = "https://api.github.com/repos/hasankaraibis/Ulukun/releases?per_page=10" }
    if (-not $Dir) { $Dir = Join-Path $env:LOCALAPPDATA "Programs\Ulukun" }

    if (-not [Environment]::Is64BitOperatingSystem -or [Environment]::OSVersion.Version.Build -lt 19041) {
        throw "Ulukun needs 64-bit Windows 10 (version 2004 or newer) or Windows 11."
    }
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072      # TLS 1.2
    $releases = Invoke-RestMethod $Api -UseBasicParsing
    $file = $releases | ForEach-Object { $_.assets } | Where-Object { $_.name -like "Ulukun-Setup-*.exe" } |
        Select-Object -First 1
    if (-not $file) { throw "There is no finished release of Ulukun yet." }
    if ($file.digest -notlike "sha256:*") { throw "GitHub lists no checksum for $($file.name), so it wasn't installed." }

    $work = Join-Path ([IO.Path]::GetTempPath()) ("ulukun-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory $work | Out-Null
    try {
        $setup = Join-Path $work $file.name
        Write-Host "Downloading $($file.name) ($([math]::Round($file.size / 1MB)) MB)..."
        Invoke-WebRequest $file.browser_download_url -OutFile $setup -UseBasicParsing
        if ("sha256:" + (Get-FileHash $setup -Algorithm SHA256).Hash -ne $file.digest) {
            throw "The download is damaged or was changed (wrong checksum), so it wasn't installed. Try again."
        }

        # Started through Explorer: programs started by a Store app (such as the Claude app) get a private copy of
        # AppData, and Ulukun would end up where nothing else can see it.
        $done = Join-Path $work "done.txt"
        $start = if ($NoStart) { "" } else { "if `"%code%`"==`"0`" start `"`" `"$Dir\Ulukun.exe`"" }
        $cmd = Join-Path $work "install.cmd"
        @("@echo off", "chcp 65001 >nul", "title Installing Ulukun",
          "`"$setup`" /SILENT /SUPPRESSMSGBOXES /NORESTART /DIR=`"$Dir`"", "set code=%errorlevel%", $start,
          ">`"$done`" echo %code%") -join "`r`n" |
            ForEach-Object { [IO.File]::WriteAllText($cmd, "$_`r`n", (New-Object Text.UTF8Encoding $false)) }
        Write-Host "Installing..."
        explorer.exe $cmd
        $end = (Get-Date).AddMinutes(5)
        while (-not (Test-Path $done) -and (Get-Date) -lt $end) { Start-Sleep -Milliseconds 300 }
        if (-not (Test-Path $done)) { throw "The installer didn't finish within 5 minutes." }
        Start-Sleep -Milliseconds 200
        $code = (Get-Content $done -Raw).Trim()
        if ($code -ne "0") {
            throw "The installer stopped (code $code). If Ulukun is running, right-click its icon next to the clock, choose Quit, and try again."
        }
    } finally {
        Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
    }

    Write-Host ""
    Write-Host "Installed: $(& "$Dir\ulukun-cli.exe" --version)"
    Write-Host "To let Claude control your lights, run this and choose Yes in Ulukun's window:"
    Write-Host "  & `"$Dir\ulukun-cli.exe`" setup"
} @args
