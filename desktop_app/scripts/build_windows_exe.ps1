<#
.SYNOPSIS
  Reproducible white-label Windows (.exe) build & Inno Setup packaging script for school-erp-saas.
.EXAMPLE
  pwsh desktop_app/scripts/build_windows_exe.ps1 -Flavor future_academy_ye -Version 2.6.0
#>
param(
  [ValidateSet("future_academy_ye", "sanaa_public_01")]
  [string]$Flavor = "future_academy_ye",
  [string]$Version = "2.6.0",
  [switch]$SkipCodeSign
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$DesktopDir = Resolve-Path (Join-Path $ScriptDir "..")
$RepoRoot = Resolve-Path (Join-Path $DesktopDir "..")
$MobileAppDir = Join-Path $RepoRoot "mobile_app"
$FlavorJson = Join-Path $MobileAppDir "flavors\$Flavor.json"
$DesktopConfig = Get-Content (Join-Path $DesktopDir "config\white_label_flavors.json") -Raw | ConvertFrom-Json
$FlavorMeta = $DesktopConfig.flavors.$Flavor
$DistDir = Join-Path $DesktopDir "dist\$Flavor"

if (-not (Test-Path $FlavorJson)) {
  throw "Flavor configuration not found: $FlavorJson"
}

New-Item -ItemType Directory -Force -Path $DistDir | Out-Null

Write-Host "==> Building Flutter Windows x64 Release binary for '$Flavor' (BASE_DOMAIN=$($FlavorMeta.baseDomain))"
Push-Location $MobileAppDir
try {
  flutter pub get
  flutter build windows --release --dart-define-from-file="$FlavorJson"
} finally {
  Pop-Location
}

$BuildReleaseDir = Join-Path $MobileAppDir "build\windows\x64\runner\Release"
if (-not (Test-Path $BuildReleaseDir)) {
  throw "Flutter Windows Release output not found at '$BuildReleaseDir'. Ensure flutter desktop support is enabled."
}
$InnoScript = Join-Path $DesktopDir "installer\school_erp_setup.iss"

Write-Host "==> Packaging Windows installer (.exe) via Inno Setup"
iscc `
  "/DFlavorSlug=$Flavor" `
  "/DSchoolNameEn=$($FlavorMeta.schoolNameEn)" `
  "/DExeName=$($FlavorMeta.executableName)" `
  "/DAppVersion=$Version" `
  "/DSourceBuildDir=$BuildReleaseDir" `
  "/DOutputDistDir=$DistDir" `
  "$InnoScript"

$SetupExe = Join-Path $DistDir "SchoolERP-$Flavor-$Version-Setup.exe"

if (-not $SkipCodeSign) {
  if (-not $env:WINDOWS_CERT_PFX_PATH -or -not $env:WINDOWS_CERT_PASSWORD) {
    throw "Set WINDOWS_CERT_PFX_PATH and WINDOWS_CERT_PASSWORD via CI secret store (or pass -SkipCodeSign for unsigned CI preview)."
  }
  Write-Host "==> Authenticode signing $SetupExe"
  signtool sign /f "$env:WINDOWS_CERT_PFX_PATH" /p "$env:WINDOWS_CERT_PASSWORD" `
    /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 "$SetupExe"
}

$Hash = (Get-FileHash -Path $SetupExe -Algorithm SHA256).Hash
"$Hash  $(Split-Path -Leaf $SetupExe)" | Out-File -FilePath (Join-Path $DistDir "SHA256SUMS.txt") -Encoding ascii
Write-Host "[OK] Windows installer ready: $SetupExe (SHA256: $Hash)"
