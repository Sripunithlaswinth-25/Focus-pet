# Builds dist\DesktopPet.exe
#   .\build.ps1 -Repo yourname/desktop-pet -Version 12.0.0
param(
    [string]$Repo = "",
    [string]$Version = "12.0.0",
    [string]$Python = "python"
)
# pip and PyInstaller log to stderr, so failures are judged by exit code instead
$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot

function Assert-Ok { if ($LASTEXITCODE -ne 0) { throw "Build step failed" } }

$info = "VERSION = `"$Version`"`nREPO = `"$Repo`"`n"
[IO.File]::WriteAllText("$PSScriptRoot\build_info.py", $info)

& $Python -m pip install -q -r requirements.txt; Assert-Ok
& $Python make_logos.py; Assert-Ok
& $Python -m PyInstaller --noconfirm --clean DesktopPet.spec; Assert-Ok

$hash = (Get-FileHash dist\DesktopPet.exe -Algorithm SHA256).Hash.ToLower()
[IO.File]::WriteAllText("$PSScriptRoot\dist\DesktopPet.exe.sha256", "$hash  DesktopPet.exe`n")
Write-Host "Built dist\DesktopPet.exe (version $Version)"
