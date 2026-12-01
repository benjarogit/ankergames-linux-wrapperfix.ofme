<#
.SYNOPSIS
    Installs or removes the HLA-NoVR mod in an AnkerGames Half-Life: Alyx
    installation (Windows).

.DESCRIPTION
    Same files as the Linux installer: the mod's "game" folder is copied over
    the game folder, the two files it replaces are kept as *.before-novr, and
    the added files are listed in .novr-files so -Uninstall can remove them.

    Launch the mod with
      -novr -vsync +vr_enable_fake_vr 1
    (AnkerGames: Manage -> General -> Launch arguments).

.PARAMETER GameDir
    The game folder that contains bin\win64, for example
    C:\Games\AnkerGames\Games\Half-Life  Alyx-265\Half-Life Alyx\game

.PARAMETER Source
    The downloaded archive (HLA-NoVR-steam_deck.zip) or the "game" folder
    inside it. Download: https://github.com/HLANoVR/HLA-NoVR

.PARAMETER Uninstall
    Remove the mod again and restore the two patched files.

.EXAMPLE
    .\install-half-life-alyx-novr.ps1 -GameDir "C:\...\game" `
        -Source "$env:USERPROFILE\Downloads\HLA-NoVR-steam_deck.zip"

.NOTES
    Untested: written from the Linux installer, no Windows machine here.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$GameDir,
    [string]$Source,
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'

function Fail($message) {
    Write-Error $message
    exit 1
}

if (-not (Test-Path -LiteralPath $GameDir -PathType Container)) {
    Fail "no such directory: $GameDir"
}
$game = (Resolve-Path -LiteralPath $GameDir).Path
if (-not (Test-Path -LiteralPath (Join-Path $game 'bin\win64\hlvr.exe'))) {
    Fail "not a Half-Life: Alyx game folder: $game"
}

$patched = @('hlvr\gameinfo.gi', 'hlvr\cfg\skill_manifest.cfg')

if ($Uninstall) {
    foreach ($rel in $patched) {
        $backup = Join-Path $game "$rel.before-novr"
        if (Test-Path -LiteralPath $backup) {
            Move-Item -LiteralPath $backup -Destination (Join-Path $game $rel) -Force
            Write-Host "restored $rel"
        }
    }
    $list = Join-Path $game '.novr-files'
    if (Test-Path -LiteralPath $list) {
        foreach ($rel in Get-Content -LiteralPath $list) {
            $file = Join-Path $game $rel
            if (Test-Path -LiteralPath $file) {
                Remove-Item -LiteralPath $file -Force
            }
        }
        Remove-Item -LiteralPath $list -Force
    }
    foreach ($dir in @('novr', 'novr_viewmodels', 'hlvr_addons\novr')) {
        $path = Join-Path $game $dir
        if (Test-Path -LiteralPath $path) {
            Remove-Item -LiteralPath $path -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
    Write-Host "HLA-NoVR removed from $game"
    exit 0
}

if (-not $Source) {
    Fail "pass -Source with the mod archive or its game folder"
}
if (-not (Test-Path -LiteralPath $Source)) {
    Fail "no such file or folder: $Source"
}

$temp = $null
try {
    $item = Get-Item -LiteralPath $Source
    if ($item.PSIsContainer) {
        $src = $item.FullName
    }
    elseif ($item.Extension -eq '.zip') {
        $temp = Join-Path ([System.IO.Path]::GetTempPath()) ("hla-novr-" + [guid]::NewGuid())
        Expand-Archive -LiteralPath $item.FullName -DestinationPath $temp
        $info = Get-ChildItem -LiteralPath $temp -Recurse -Filter 'gameinfo.gi' |
            Where-Object { $_.FullName -match '\\game\\hlvr\\gameinfo.gi$' } |
            Select-Object -First 1
        if (-not $info) { Fail "no game\hlvr\gameinfo.gi in $($item.FullName)" }
        $src = Split-Path -Parent $info.DirectoryName
    }
    else {
        Fail "pass a .zip or the mod's game folder, not $($item.Name)"
    }

    if (-not (Test-Path -LiteralPath (Join-Path $src 'hlvr\gameinfo.gi'))) {
        Fail "no hlvr\gameinfo.gi in $src - pass the archive's game folder"
    }
    if (-not (Test-Path -LiteralPath (Join-Path $src 'novr\pak01_dir.vpk'))) {
        Fail "no novr\pak01_dir.vpk in $src - this is not the NoVR build"
    }
    $gameinfo = Get-Content -LiteralPath (Join-Path $src 'hlvr\gameinfo.gi') -Raw
    if ($gameinfo -notmatch 'novr') {
        Fail "hlvr\gameinfo.gi does not add the novr search paths"
    }

    foreach ($rel in $patched) {
        $target = Join-Path $game $rel
        $backup = "$target.before-novr"
        if ((Test-Path -LiteralPath $target) -and -not (Test-Path -LiteralPath $backup)) {
            Copy-Item -LiteralPath $target -Destination $backup
        }
    }

    $list = Join-Path $game '.novr-files'
    if (-not (Test-Path -LiteralPath $list)) {
        $relative = Get-ChildItem -LiteralPath $src -Recurse -File |
            ForEach-Object { $_.FullName.Substring($src.Length + 1) } |
            Where-Object { $_ -ne 'hlvr\gameinfo.gi' -and $_ -ne 'hlvr\cfg\skill_manifest.cfg' }
        Set-Content -LiteralPath $list -Value $relative -Encoding UTF8
    }

    Copy-Item -Path (Join-Path $src '*') -Destination $game -Recurse -Force

    $pak = Join-Path $game 'novr\pak01_dir.vpk'
    $size = [math]::Round((Get-Item -LiteralPath $pak).Length / 1MB)
    Write-Host "HLA-NoVR installed in $game"
    Write-Host "  files added         $((Get-Content -LiteralPath $list).Count)"
    Write-Host "  novr pak            $size MB"
    Write-Host "Start it with: -novr -vsync +vr_enable_fake_vr 1"
}
finally {
    if ($temp -and (Test-Path -LiteralPath $temp)) {
        Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue
    }
}
