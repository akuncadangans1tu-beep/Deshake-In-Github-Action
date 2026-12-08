[CmdletBinding()]
param(
  [string]$Dest = ".tools",
  [string]$VendorDir = "vendor"
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.IO.Compression.FileSystem

function Info($m) { Write-Host "[deps] $m" }

$Dest      = (New-Item -ItemType Directory -Force -Path $Dest).FullName
$VendorDir = (New-Item -ItemType Directory -Force -Path $VendorDir).FullName

function Test-Zip($path) {
  try {
    $z = [System.IO.Compression.ZipFile]::OpenRead($path)
    $ok = $z.Entries.Count -gt 0
    $z.Dispose()
    return $ok
  } catch { return $false }
}

function Save-Url($url, $out) {
  Info "GET $url"
  Invoke-WebRequest -Uri $url -OutFile $out -UseBasicParsing -MaximumRedirection 10 `
    -TimeoutSec 300 -Headers @{ 'User-Agent' = 'Mozilla/5.0 (GitHubActions)' }
  if (-not (Test-Path $out)) { throw "no file downloaded" }
  if ((Get-Item $out).Length -lt 20000) { throw "response too small (probably an HTML page)" }
  if (-not (Test-Zip $out)) { throw "not a valid zip" }
}

function Get-FirstZip($urls, $out) {
  foreach ($u in $urls) {
    if ([string]::IsNullOrWhiteSpace($u)) { continue }
    try { Save-Url $u $out; Info "OK $u"; return $true }
    catch { Info "failed $u -> $($_.Exception.Message)"; Remove-Item $out -Force -ErrorAction SilentlyContinue }
  }
  return $false
}

function Get-GitHubReleaseZipUrls($repo, $pattern) {
  try {
    $h = @{ 'User-Agent' = 'gh-actions'; 'Accept' = 'application/vnd.github+json' }
    if ($env:GITHUB_TOKEN) { $h['Authorization'] = "Bearer $env:GITHUB_TOKEN" }
    $rel = Invoke-RestMethod -Uri "https://api.github.com/repos/$repo/releases/latest" -Headers $h -TimeoutSec 60
    return @($rel.assets | Where-Object { $_.name -match $pattern } | ForEach-Object { $_.browser_download_url })
  } catch { return @() }
}

function Get-DeshakerUrls {
  $urls = @()
  $rx = 'href\s*=\s*[\x22\x27]([^\x22\x27]+\.zip)[\x22\x27]'
  foreach ($page in @('http://www.guthspot.se/video/deshaker.htm', 'https://www.guthspot.se/video/deshaker.htm')) {
    try {
      $html = (Invoke-WebRequest -Uri $page -UseBasicParsing -TimeoutSec 60).Content
      foreach ($m in [regex]::Matches($html, $rx, 'IgnoreCase')) {
        $href = $m.Groups[1].Value
        if ($href -match '^https?://') { $urls += $href }
        else { $urls += ([Uri]::new([Uri]$page, $href)).AbsoluteUri }
      }
    } catch { Info "page scrape failed: $page" }
  }
  $urls += 'http://www.guthspot.se/video/files/Deshaker30.zip'
  $urls += 'https://www.videohelp.com/download/Deshaker30.zip'
  return @($urls | Select-Object -Unique)
}

function Get-VendorZip($match) {
  $f = Get-ChildItem $VendorDir -Filter '*.zip' -ErrorAction SilentlyContinue |
       Where-Object { $_.Name -match $match } | Select-Object -First 1
  if ($f) { return $f.FullName } else { return $null }
}

# ---------------------------------------------------------------- VirtualDub2
$vdDir  = Join-Path $Dest 'virtualdub'
$haveVd = (Test-Path $vdDir) -and
          (@(Get-ChildItem $vdDir -Recurse -Include 'vdub*.exe','VirtualDub*.exe' -ErrorAction SilentlyContinue).Count -gt 0)
if ($haveVd) { Info "VirtualDub already present (cache)" }
else {
  $zip = Join-Path $Dest 'virtualdub.zip'
  $vendor = Get-VendorZip '(?i)virtualdub'
  if ($vendor) {
    Info "using vendor zip: $vendor"
    Copy-Item $vendor $zip -Force
    if (-not (Test-Zip $zip)) { throw "vendor VirtualDub zip is not a valid zip" }
  } else {
    $urls = @()
    $urls += Get-GitHubReleaseZipUrls 'shekh/VirtualDub2' '\.zip$'
    $urls += 'https://sourceforge.net/projects/virtualdub2/files/latest/download'
    $urls += 'https://sourceforge.net/projects/virtualdub/files/latest/download'
    if (-not (Get-FirstZip $urls $zip)) {
      throw "Could not download VirtualDub. Commit VirtualDub2 zip into vendor/ (see vendor/README.md)."
    }
  }
  Expand-Archive -LiteralPath $zip -DestinationPath $vdDir -Force
}

# ---------------------------------------------------------------- Deshaker
$dsDir  = Join-Path $Dest 'deshaker'
$haveDs = (Test-Path $dsDir) -and
          (@(Get-ChildItem $dsDir -Recurse -Filter '*.vdf' -ErrorAction SilentlyContinue).Count -gt 0)
if ($haveDs) { Info "Deshaker already present (cache)" }
else {
  $zip = Join-Path $Dest 'deshaker.zip'
  $vendor = Get-VendorZip '(?i)deshaker'
  if ($vendor) {
    Info "using vendor zip: $vendor"
    Copy-Item $vendor $zip -Force
    if (-not (Test-Zip $zip)) { throw "vendor Deshaker zip is not a valid zip" }
  } else {
    if (-not (Get-FirstZip (Get-DeshakerUrls) $zip)) {
      throw "Could not download Deshaker. Download it from http://www.guthspot.se/video/deshaker.htm and commit the zip into vendor/."
    }
  }
  Expand-Archive -LiteralPath $zip -DestinationPath $dsDir -Force
}

# ---------------------------------------------------------------- FFmpeg
$ffDir = Join-Path $Dest 'ffmpeg'
$ffexe = Get-ChildItem $ffDir -Recurse -Filter 'ffmpeg.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $ffexe) {
  $zip = Join-Path $Dest 'ffmpeg.zip'
  $urls = @('https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip')
  if (-not (Get-FirstZip $urls $zip)) { throw "Could not download FFmpeg for Windows." }
  Expand-Archive -LiteralPath $zip -DestinationPath $ffDir -Force
  $ffexe = Get-ChildItem $ffDir -Recurse -Filter 'ffmpeg.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
}
if (-not $ffexe) { throw "ffmpeg.exe not found after extraction" }
$bin = $ffexe.Directory.FullName
Info "ffmpeg bin: $bin"
if ($env:GITHUB_PATH) { Add-Content -Path $env:GITHUB_PATH -Value $bin }
$env:PATH = "$bin;$env:PATH"

Info "VirtualDub executables:"
Get-ChildItem $vdDir -Recurse -Include 'vdub*.exe','VirtualDub*.exe' -ErrorAction SilentlyContinue |
  ForEach-Object { Info ("  " + $_.FullName) }
Info "Deshaker plugins:"
Get-ChildItem $dsDir -Recurse -Filter '*.vdf' -ErrorAction SilentlyContinue |
  ForEach-Object { Info ("  " + $_.FullName) }

if ($env:GITHUB_OUTPUT) {
  Add-Content -Path $env:GITHUB_OUTPUT -Value "vdub_dir=$vdDir"
  Add-Content -Path $env:GITHUB_OUTPUT -Value "plugin_dir=$dsDir"
}
