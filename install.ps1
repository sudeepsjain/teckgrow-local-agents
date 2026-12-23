<#
.SYNOPSIS
  Installs TeckGrow Local Agents for the current Windows user. No administrator rights needed.

.DESCRIPTION
  1. Downloads uv (Astral's Python manager), pinned to one version and checked against its SHA-256.
  2. Uses uv to install a private Python 3.12 and a virtual environment. Your system Python isn't touched.
  3. Installs the tool and copies the package catalogue.
  4. Checks your processor, graphics, NPU and memory.
  5. Opens the setup page in your browser, where you choose and install the model.

  Everything goes into %LOCALAPPDATA%\TeckGrowAgents (or -InstallDir). To remove it, run
  `tgagent stop` and delete that folder.

.PARAMETER Source
  Folder holding the tool's source (pyproject.toml, catalogue.json, packages\). Defaults to the folder
  this script is in.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File install.ps1
#>
[CmdletBinding()]
param(
  [string]$Source = '',
  [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'TeckGrowAgents'),
  [switch]$NoLaunch,
  [switch]$NoShortcut
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

# uv 0.14.0, from https://github.com/astral-sh/uv/releases/tag/0.14.0
$UvVersion = '0.14.0'
$UvUrl = "https://github.com/astral-sh/uv/releases/download/$UvVersion/uv-x86_64-pc-windows-msvc.zip"
$UvSha256 = '4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f'

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Green }

if (-not $Source) { $Source = Split-Path -Parent $MyInvocation.MyCommand.Path }

# ---- 0. checks ------------------------------------------------------------------------
if ($env:OS -ne 'Windows_NT') { throw 'This version runs on Windows only.' }
$build = [Environment]::OSVersion.Version.Build
if ($build -lt 19041) { throw "Windows 10 (version 2004) or Windows 11 is needed. This is build $build." }
$arch = $env:PROCESSOR_ARCHITECTURE
if ($arch -ne 'AMD64') {
  throw "This installer supports x64 PCs for now (this one is $arch). Arm64 support is planned."
}
if (-not (Test-Path (Join-Path $Source 'pyproject.toml'))) { throw "Can't find the tool's source in $Source" }
$Source = (Resolve-Path $Source).Path

New-Item -ItemType Directory -Force $InstallDir | Out-Null
$Bin = Join-Path $InstallDir 'bin'
New-Item -ItemType Directory -Force $Bin | Out-Null
$env:TGAGENT_HOME = $InstallDir

# ---- 1. uv ----------------------------------------------------------------------------
$Uv = Join-Path $Bin 'uv.exe'
$have = if (Test-Path $Uv) { (& $Uv --version) -match [regex]::Escape($UvVersion) } else { $false }
if (-not $have) {
  Step "Downloading uv $UvVersion"
  $dl = Join-Path $env:TEMP ("tg-uv-" + [guid]::NewGuid() + '.zip')
  Invoke-WebRequest -Uri $UvUrl -OutFile $dl -UseBasicParsing
  $got = (Get-FileHash $dl -Algorithm SHA256).Hash.ToLower()
  if ($got -ne $UvSha256) {
    Remove-Item $dl -Force
    throw "uv's checksum didn't match (got $got). Nothing was installed."
  }
  $unz = Join-Path $env:TEMP ("tg-uv-" + [guid]::NewGuid())
  Expand-Archive $dl -DestinationPath $unz
  Copy-Item (Join-Path $unz 'uv.exe') $Uv -Force
  Remove-Item $dl, $unz -Recurse -Force
}
Write-Host "uv: $(& $Uv --version) (checksum verified)"

# ---- 2. Python and the tool -----------------------------------------------------------
$env:UV_PYTHON_INSTALL_DIR = Join-Path $InstallDir 'python'
$env:UV_CACHE_DIR = Join-Path $InstallDir 'cache'
$Venv = Join-Path $InstallDir 'venv'
Step 'Installing a private Python 3.12'
& $Uv python install 3.12
if ($LASTEXITCODE) { throw 'uv could not install Python.' }
if (-not (Test-Path (Join-Path $Venv 'Scripts\python.exe'))) {
  & $Uv venv $Venv --python 3.12
  if ($LASTEXITCODE) { throw 'uv could not create the environment.' }
}
$Py = Join-Path $Venv 'Scripts\python.exe'
Step 'Installing TeckGrow Local Agents'
& $Uv pip install --python $Py "$Source[cloud,finance]"
if ($LASTEXITCODE) { throw 'Installing the tool failed.' }
$Tg = Join-Path $Venv 'Scripts\tgagent.exe'

# ---- 3. package catalogue -------------------------------------------------------------
$Cat = Join-Path $InstallDir 'catalogue'
if (Test-Path $Cat) { Remove-Item $Cat -Recurse -Force }
New-Item -ItemType Directory -Force $Cat | Out-Null
Copy-Item (Join-Path $Source 'catalogue.json') $Cat
Copy-Item (Join-Path $Source 'packages') $Cat -Recurse
Get-ChildItem $Cat -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force
& $Tg config --catalogue (Join-Path $Cat 'catalogue.json') | Out-Null

# ---- 4. launcher ----------------------------------------------------------------------
$Launcher = Join-Path $InstallDir 'TeckGrow Agents.cmd'
@"
@echo off
set TGAGENT_HOME=$InstallDir
"$Tg" ui
"@ | Set-Content -Path $Launcher -Encoding ascii
if (-not $NoShortcut) {
$Menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'TeckGrow Agents.lnk'
$sh = (New-Object -ComObject WScript.Shell).CreateShortcut($Menu)
$sh.TargetPath = $Launcher
$sh.WorkingDirectory = $InstallDir
$sh.Description = 'Private agents with a small model on this PC'
$sh.Save()
}

# ---- 5. machine check and setup page --------------------------------------------------
Step 'Checking this machine'
& $Tg check | Out-Null
& $Tg status
Write-Host "`nInstalled in $InstallDir"
Write-Host "Start it any time from the Start menu: TeckGrow Agents"
if (-not $NoLaunch) {
  Step 'Opening the setup page (keep this window open while you use it)'
  & $Tg ui
}
