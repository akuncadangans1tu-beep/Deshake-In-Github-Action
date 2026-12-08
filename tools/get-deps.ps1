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

# real bitness from the PE header (file names lie: both Deshaker zips contain Deshaker.vdf)
function Get-PEBits($path) {
  try {
    $fs = [System.IO.File]::OpenRead($path)
    $br = New-Object System.IO.BinaryReader($fs)
    if ($br.ReadUInt16() -ne 0x5A4D) { $br.Close(); return 0 }
    $fs.Position = 0x3C
    $off = $br.ReadUInt32()
    $fs.Position = $off
    if ($br.ReadUInt32() -ne 0x00004550) { $br.Close(); return 0 }
    $m = $br.ReadUInt16()
    $br.Close()
    switch ($m) { 0x014c { 32 } 0x8664 { 64 } default { 0 } }
  } catch { return 0 }
}

function Find-7Zip {
  $c = Get-Command 7z.exe -ErrorAction SilentlyContinue
  if ($c) { return $c.Source }
  foreach ($p in @("$env:ProgramFiles\7-Zip\7z.exe", "${env:ProgramFiles(x86)}\7-Zip\7z.exe")) {
    if (Test-Path $p) { return $p }
  }
  Info "7-Zip not found -> installing via chocolatey"
  choco install 7zip.install -y --no-progress | Out-Host
  if (Test-Path "$env:ProgramFiles\7-Zip\7z.exe") { return "$env:ProgramFiles\7-Zip\7z.exe" }
  throw "7-Zip is required to extract .7z archives"
}

function Test-Archive($path) {
  if (-not (Test-Path $path)) { return $false }
  if ((Get-Item $path).Length -lt 20000) { return $false }
  $sz = Find-7Zip
  & $sz t $path *> $null
  return ($LASTEXITCODE -eq 0)
}

function Save-Url($url, $out) {
  Info "GET $url"
  $done = $false
  for ($i = 1; $i -le 3; $i++) {
    try {
      Invoke-WebRequest -Uri $url -OutFile $out -UseBasicParsing -MaximumRedirection 10 -TimeoutSec 300 `
        -Headers @{ 'User-Agent' = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) GitHubActions' }
      $done = $true; break
    } catch {
      Info "attempt $i failed: $($_.Exception.Message)"
      Start-Sleep -Seconds (2 * $i)
    }
  }
  if (-not $done) { throw "download failed" }
  if (-not (Test-Archive $out)) { throw "downloaded file is not a valid archive" }
}

function Get-FirstArchive($urls, $out) {
  foreach ($u in $urls) {
    if ([string]::IsNullOrWhiteSpace($u)) { continue }
    try { Save-Url $u $out; Info "OK $u"; return $true }
    catch { Info "failed $u -> $($_.Exception.Message)"; Remove-Item $out -Force -ErrorAction SilentlyContinue }
  }
  return $false
}

function Expand-Any($archive, $dest) {
  New-Item -ItemType Directory -Force -Path $dest | Out-Null
  $sz = Find-7Zip
  & $sz x -y "-o$dest" $archive | Out-Host
  if ($LASTEXITCODE -ne 0) { throw "extraction failed: $archive" }
}

function Get-VendorArchive($match) {
  $f = Get-ChildItem $VendorDir -Recurse -Include '*.zip','*.7z' -ErrorAction SilentlyContinue |
       Where-Object { $_.Name -match $match } | Select-Object -First 1
  if ($f) { return $f.FullName } else { return $null }
}

function Get-VdExes($dir) {
  if (-not (Test-Path $dir)) { return @() }
  @(Get-ChildItem $dir -Recurse -Filter '*.exe' -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -match '^(vdub|virtualdub)' })
}

function Get-DeshakerPageUrls {
  $urls = @()
  $rx = 'href\s*=\s*[\x22\x27]([^\x22\x27]+\.(zip|7z|vdf))[\x22\x27]'
  foreach ($page in @('https://www.guthspot.se/video/deshaker.htm','http://www.guthspot.se/video/deshaker.htm')) {
    try {
      $html = (Invoke-WebRequest -Uri $page -UseBasicParsing -TimeoutSec 60).Content
      foreach ($m in [regex]::Matches($html, $rx, 'IgnoreCase')) {
        $href = $m.Groups[1].Value
        if ($href -match '(?i)deshaker') {
          if ($href -match '^https?://') { $urls += $href }
          else { $urls += ([Uri]::new([Uri]$page, $href)).AbsoluteUri }
        }
      }
    } catch { Info "page scrape failed: $page" }
  }
  return @($urls | Select-Object -Unique)
}

# ------------------------------------------------------------------ VirtualDub2
$vdDir = Join-Path $Dest 'virtualdub'
$x64   = Join-Path $vdDir 'x64'
$x86   = Join-Path $vdDir 'x86'

if (@(Get-VdExes $vdDir).Count -gt 0) { Info "VirtualDub already present (cache)" }
else {
  $vendor = Get-VendorArchive '(?i)virtualdub'
  if ($vendor) {
    Info "using vendor archive: $vendor"
    Expand-Any $vendor $x64
  } else {
    $urls = @()
    if ($env:VIRTUALDUB_URL) { $urls += $env:VIRTUALDUB_URL }
    $urls += 'https://github.com/v0lt/VirtualDub2/releases/download/2.5.7/VirtualDub2_v2.5.7.1257.7z'
    $urls += 'https://github.com/v0lt/VirtualDub2/releases/download/2.4.3/VirtualDub2_v2.4.3.944.7z'
    $urls += 'https://github.com/v0lt/VirtualDub2/releases/download/2.3.0/VirtualDub2_v2.3.0.845.7z'
    $urls += 'https://sourceforge.net/projects/vdfiltermod/files/VirtualDub%20pack/version%2020/VirtualDub2_44282.zip/download'
    $arc = Join-Path $Dest 'virtualdub-x64.arc'
    if (-not (Get-FirstArchive $urls $arc)) {
      throw "Could not download VirtualDub. Commit a VirtualDub2 .7z/.zip into vendor/."
    }
    Expand-Any $arc $x64
  }
  if (@(Get-VdExes $x64).Count -eq 0) {
    Info "extracted tree:"
    Get-ChildItem $x64 -Recurse -ErrorAction SilentlyContinue | Select-Object -First 40 |
      ForEach-Object { Info ("  " + $_.FullName) }
    throw "No vdub2.exe / VirtualDub2.exe found after extraction."
  }
  # optional 32-bit build (only needed for a 32-bit-only Deshaker)
  try {
    $a32 = Join-Path $Dest 'virtualdub-x86.arc'
    $u32 = @('https://github.com/v0lt/VirtualDub2/releases/download/2.4.3/VirtualDub2_v2.4.3.944_win32.7z')
    if (Get-FirstArchive $u32 $a32) { Expand-Any $a32 $x86 }
  } catch { Info "32-bit VirtualDub is optional - skipped" }
}

# ------------------------------------------------------------------ Deshaker
$dsDir = Join-Path $Dest 'deshaker'
$vdfAll = @(Get-ChildItem $dsDir -Recurse -Filter '*.vdf' -ErrorAction SilentlyContinue)
$vdf64  = @($vdfAll | Where-Object { (Get-PEBits $_.FullName) -eq 64 })
$vd64   = @(Get-VdExes $vdDir | Where-Object { (Get-PEBits $_.FullName) -eq 64 })
$haveDs = ($vdfAll.Count -gt 0) -and (($vdf64.Count -gt 0) -or ($vd64.Count -eq 0))

if ($haveDs) { Info "Deshaker already present (cache)" }
else {
  $vendor = Get-VendorArchive '(?i)deshaker'
  if ($vendor) {
    Info "using vendor archive: $vendor"
    Expand-Any $vendor $dsDir
  } else {
    $page = Get-DeshakerPageUrls
    $u64 = @()
    $u32 = @()
    if ($env:DESHAKER_URL) { $u64 += $env:DESHAKER_URL }
    $u64 += 'https://www.guthspot.se/video/files/Deshaker31_64.zip'
    $u64 += 'http://www.guthspot.se/video/files/Deshaker31_64.zip'
    $u64 += @($page | Where-Object { $_ -match '64' })
    $u32 += 'https://www.guthspot.se/video/files/Deshaker31.zip'
    $u32 += 'http://www.guthspot.se/video/files/Deshaker31.zip'
    $u32 += @($page | Where-Object { $_ -notmatch '64' })

    $a64 = Join-Path $Dest 'deshaker64.arc'
    if (Get-FirstArchive $u64 $a64) { Expand-Any $a64 (Join-Path $dsDir 'x64') }
    try {
      $a32 = Join-Path $Dest 'deshaker32.arc'
      if (Get-FirstArchive $u32 $a32) { Expand-Any $a32 (Join-Path $dsDir 'x86') }
    } catch { Info "32-bit Deshaker optional - skipped" }

    $got64 = @(Get-ChildItem $dsDir -Recurse -Filter '*.vdf' -ErrorAction SilentlyContinue |
               Where-Object { (Get-PEBits $_.FullName) -eq 64 })
    if ($got64.Count -eq 0) {
      Info "no 64-bit plugin yet -> GitHub mirror bundle fallback"
      $bundle = Join-Path $Dest 'bundle.arc'
      $bu = @('https://raw.githubusercontent.com/MadisonTBlake/BatchStabilizer/master/VirutalDub_Deshaker_FFMPEG.zip')
      if (Get-FirstArchive $bu $bundle) {
        $tmp = Join-Path $Dest 'bundle'
        Expand-Any $bundle $tmp
        Get-ChildItem $tmp -Recurse -Filter '*.vdf' -ErrorAction SilentlyContinue |
          Where-Object { $_.Name -match '(?i)deshaker' } |
          ForEach-Object {
            $b = Get-PEBits $_.FullName
            $sub = if ($b -eq 64) { 'x64' } else { 'x86' }
            $d = Join-Path $dsDir $sub
            New-Item -ItemType Directory -Force -Path $d | Out-Null
            Copy-Item $_.FullName (Join-Path $d ("Deshaker{0}.vdf" -f $b)) -Force
            Info ("bundle plugin: {0}-bit" -f $b)
          }
      }
    }
  }
  $final = @(Get-ChildItem $dsDir -Recurse -Filter '*.vdf' -ErrorAction SilentlyContinue)
  if ($final.Count -eq 0) { throw "No Deshaker .vdf found. Put the plugin zip into vendor/." }
}

# ------------------------------------------------------------------ FFmpeg
$ffDir = Join-Path $Dest 'ffmpeg'
$ffexe = Get-ChildItem $ffDir -Recurse -Filter 'ffmpeg.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $ffexe) {
  $arc = Join-Path $Dest 'ffmpeg.arc'
  $urls = @('https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip')
  if (-not (Get-FirstArchive $urls $arc)) { throw "Could not download FFmpeg for Windows." }
  Expand-Any $arc $ffDir
  $ffexe = Get-ChildItem $ffDir -Recurse -Filter 'ffmpeg.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
}
if (-not $ffexe) { throw "ffmpeg.exe not found after extraction" }
$bin = $ffexe.Directory.FullName
if ($env:GITHUB_PATH) { Add-Content -Path $env:GITHUB_PATH -Value $bin }
$env:PATH = "$bin;$env:PATH"

Info "VirtualDub executables:"
Get-VdExes $vdDir | ForEach-Object { Info ("  {0}-bit  {1}" -f (Get-PEBits $_.FullName), $_.FullName) }
Info "Deshaker plugins:"
Get-ChildItem $dsDir -Recurse -Filter '*.vdf' -ErrorAction SilentlyContinue |
  ForEach-Object { Info ("  {0}-bit  {1}" -f (Get-PEBits $_.FullName), $_.FullName) }

if ($env:GITHUB_OUTPUT) {
  Add-Content -Path $env:GITHUB_OUTPUT -Value "vdub_dir=$vdDir"
  Add-Content -Path $env:GITHUB_OUTPUT -Value "plugin_dir=$dsDir"
}
Info "done"
