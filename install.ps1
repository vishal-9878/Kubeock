# Vexora (formerly Adheera) installer for Windows (PowerShell). No admin rights needed.
#
#   irm https://raw.githubusercontent.com/vishal-9878/vexora/main/install.ps1 | iex
#
# Installs with pipx if you have it, otherwise into its own virtualenv in
# %LOCALAPPDATA%\vexora and adds a small bin folder (only vexora-ui / vexora) to your user PATH.
# On Windows the web terminal is not available; everything else works. For the full
# experience (web terminal, bash CLI) install inside WSL with install.sh instead.
$ErrorActionPreference = 'Stop'

$Repo = 'https://github.com/vishal-9878/vexora'
$Src  = if ($env:VEXORA_SRC) { $env:VEXORA_SRC } else { "$Repo/archive/refs/heads/main.tar.gz" }

function Say($m) { Write-Host ">> $m" -ForegroundColor Magenta }

$py = $null; $pyArgs = @()
foreach ($c in @(@('py', '-3'), @('python'), @('python3'))) {
    $exe = $c[0]; $pre = @($c | Select-Object -Skip 1)
    if (Get-Command $exe -ErrorAction SilentlyContinue) {
        & $exe @pre -c 'import sys; sys.exit(sys.version_info < (3, 8))' 2>$null
        if ($LASTEXITCODE -eq 0) { $py = $exe; $pyArgs = $pre; break }
    }
}
if (-not $py) { throw 'Python 3.8 or newer is needed: https://www.python.org/downloads/ (tick "Add to PATH")' }
if (-not (Get-Command ssh -ErrorAction SilentlyContinue)) {
    throw 'The OpenSSH client is needed: Settings > Apps > Optional features > OpenSSH Client'
}

# renamed (dctl -> Adheera -> Vexora): remove an old install of this script (settings are kept and moved over)
foreach ($o in 'dynakube', 'adheera', 'dctl') {
    $Old = Join-Path $env:LOCALAPPDATA $o
    if (Test-Path (Join-Path $Old 'venv')) {
        Say "removing the old $o install in $Old (your settings are kept)"
        Remove-Item -Recurse -Force $Old
        $up = [Environment]::GetEnvironmentVariable('Path', 'User')
        $oldBin = Join-Path $Old 'bin'
        [Environment]::SetEnvironmentVariable('Path', ((($up -split ';') | Where-Object { $_ -and $_ -ne $oldBin }) -join ';'), 'User')
    }
}
if (Get-Command pipx -ErrorAction SilentlyContinue) {
    foreach ($o in 'dynakube', 'adheera', 'dctl') { pipx uninstall $o 2>$null | Out-Null }
    Say 'installing with pipx'
    pipx install --force $Src
} else {
    $Home_ = Join-Path $env:LOCALAPPDATA 'vexora'
    $Venv  = Join-Path $Home_ 'venv'
    $Bin   = Join-Path $Home_ 'bin'
    Say "installing into $Home_"
    if (Test-Path $Venv) { Remove-Item -Recurse -Force $Venv }
    & $py @pyArgs -m venv $Venv
    if ($LASTEXITCODE -ne 0) { throw 'could not create a virtualenv' }
    $vpy = Join-Path $Venv 'Scripts\python.exe'
    & $vpy -m pip install --quiet --upgrade pip 2>$null
    & $vpy -m pip install --quiet $Src
    if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }
    New-Item -ItemType Directory -Force $Bin | Out-Null
    foreach ($n in 'vexora', 'vexora-ui', 'dynakube', 'dynakube-ui', 'adheera', 'adheera-ui', 'dctl', 'dctl-ui') {
        Set-Content -Encoding ASCII (Join-Path $Bin "$n.cmd") "@`"$Venv\Scripts\$n.exe`" %*"
    }
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    if (-not (($userPath -split ';') -contains $Bin)) {
        [Environment]::SetEnvironmentVariable('Path', ($userPath.TrimEnd(';') + ';' + $Bin), 'User')
        Say "added $Bin to your PATH (open a new terminal)"
    }
}

Say 'done. Start the dashboard with:  vexora-ui'
