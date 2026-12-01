<#
.SYNOPSIS
    Start dialog for Half-Life: Alyx on Windows: language, then VR or NoVR.

.DESCRIPTION
    Same two questions as the Linux starter, as a small WinForms window:
    first the language (only when the emulator's steam_settings exists),
    then "Start in VR" / "Start without VR (HLA-NoVR)" / "Do not start".
    The mod entry is replaced by "Install HLA-NoVR" while novr\pak01_dir.vpk
    is missing.

    The chosen mode is remembered in
    %APPDATA%\ankergames-linux\half-life-alyx-mode.txt.

.PARAMETER GameDir
    The game folder that contains bin\win64, for example
    C:\Games\AnkerGames\Games\Half-Life  Alyx-265\Half-Life Alyx\game

.PARAMETER DryRun
    Print the command instead of starting the game.

.PARAMETER Mode
    vr | novr - skip both windows (for a shortcut).

.EXAMPLE
    .\half-life-alyx-starter.ps1 -GameDir "C:\...\game"

.NOTES
    Untested: written next to the Linux starter, no Windows machine here.
    AnkerGames for Windows was not tried; the Linux launcher uses its
    "Wrapper command" field for this, which may not exist there. Start it
    from a shortcut when the launcher cannot call it.
#>
[CmdletBinding()]
param(
    [string]$GameDir,
    [ValidateSet('vr', 'novr')][string]$Mode,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$NOVR_URL = 'https://github.com/bfeber/HLA-NoVR/archive/refs/heads/steam_deck.zip'
$NOVR_FLAGS = @(
    '-novr', '-vsync', '+vr_enable_fake_vr', '1',
    '+cc_subtitles', '1', '+closecaption', '1',
    '+hlvr_closed_caption_type', '1', '+cc_spectator_only', '1'
)
$LANGUAGES = @(
    'brazilian', 'bulgarian', 'czech', 'danish', 'dutch', 'english', 'finnish',
    'french', 'german', 'greek', 'hungarian', 'italian', 'japanese', 'koreana',
    'latam', 'norwegian', 'polish', 'portuguese', 'romanian', 'russian',
    'schinese', 'spanish', 'swedish', 'tchinese', 'thai', 'turkish',
    'ukrainian', 'vietnamese'
)
$LABELS = @{
    'brazilian' = 'Portugues (Brasil)'; 'bulgarian' = 'Bulgarian'
    'czech' = 'Cestina'; 'danish' = 'Dansk'; 'dutch' = 'Nederlands'
    'english' = 'English'; 'finnish' = 'Suomi'; 'french' = 'Francais'
    'german' = 'Deutsch'; 'greek' = 'Greek'; 'hungarian' = 'Magyar'
    'italian' = 'Italiano'; 'japanese' = 'Japanese'; 'koreana' = 'Korean'
    'latam' = 'Espanol (Latinoamerica)'; 'norwegian' = 'Norsk'
    'polish' = 'Polski'; 'portuguese' = 'Portugues'; 'romanian' = 'Romana'
    'russian' = 'Russian'; 'schinese' = 'Chinese (Simplified)'
    'spanish' = 'Espanol'; 'swedish' = 'Svenska'
    'tchinese' = 'Chinese (Traditional)'; 'thai' = 'Thai'; 'turkish' = 'Turkce'
    'ukrainian' = 'Ukrainian'; 'vietnamese' = 'Tieng Viet'
}

function Fail($message) {
    [System.Windows.Forms.MessageBox]::Show($message, 'Half-Life: Alyx',
        'OK', 'Error') | Out-Null
    exit 1
}

function Say($message) {
    [System.Windows.Forms.MessageBox]::Show($message, 'Half-Life: Alyx',
        'OK', 'Information') | Out-Null
}

if (-not $GameDir) {
    Fail "pass -GameDir with the game folder (the one that contains bin\win64)"
}
if (-not (Test-Path -LiteralPath $GameDir -PathType Container)) {
    Fail "no such folder: $GameDir"
}
$game = (Resolve-Path -LiteralPath $GameDir).Path
$exe = Join-Path $game 'bin\win64\hlvr.exe'
if (-not (Test-Path -LiteralPath $exe)) {
    Fail "not a Half-Life: Alyx game folder: $game"
}
$settings = Join-Path $game 'bin\win64\steam_settings'
$cfg = Join-Path $settings 'configs.user.ini'
$novr = Test-Path -LiteralPath (Join-Path $game 'novr\pak01_dir.vpk')
$stateDir = Join-Path $env:APPDATA 'ankergames-linux'
$stateFile = Join-Path $stateDir 'half-life-alyx-mode.txt'
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null

# --- language (only with the local Steam emulator) ------------------------
$lang = $null
if (Test-Path -LiteralPath $cfg) {
    $lang = (Select-String -LiteralPath $cfg -Pattern '^language=(.+)$' |
        Select-Object -Last 1).Matches.Groups[1].Value
    if ($LANGUAGES -notcontains $lang) { $lang = 'english' }
}

function Show-Language {
    param($current)
    $form = New-Object System.Windows.Forms.Form
    $form.Text = 'Half-Life: Alyx - language'
    $form.ClientSize = New-Object System.Drawing.Size(340, 120)
    $form.StartPosition = 'CenterScreen'
    $form.FormBorderStyle = 'FixedDialog'
    $form.MaximizeBox = $false
    $form.MinimizeBox = $false

    $label = New-Object System.Windows.Forms.Label
    $label.Text = "Language of the game (current: $($LABELS[$current])):"
    $label.AutoSize = $true
    $label.Location = New-Object System.Drawing.Point(12, 12)
    $form.Controls.Add($label)

    $box = New-Object System.Windows.Forms.ComboBox
    $box.DropDownStyle = 'DropDownList'
    $box.Location = New-Object System.Drawing.Point(12, 40)
    $box.Width = 316
    # the current language first, like the Linux starter
    foreach ($code in @($current) + ($LANGUAGES | Where-Object { $_ -ne $current } | Sort-Object)) {
        $prefix = ''
        if ($code -eq $current) { $prefix = '* ' }
        $box.Items.Add("$prefix$($LABELS[$code])|$code") | Out-Null
    }
    $box.SelectedIndex = 0
    $form.Controls.Add($box)

    $ok = New-Object System.Windows.Forms.Button
    $ok.Text = 'OK'; $ok.DialogResult = 'OK'
    $ok.Location = New-Object System.Drawing.Point(170, 80)
    $form.Controls.Add($ok)
    $cancel = New-Object System.Windows.Forms.Button
    $cancel.Text = 'Cancel'; $cancel.DialogResult = 'Cancel'
    $cancel.Location = New-Object System.Drawing.Point(253, 80)
    $form.Controls.Add($cancel)
    $form.AcceptButton = $ok
    $form.CancelButton = $cancel

    $form.TopMost = $true
    if ($form.ShowDialog() -ne 'OK') { return $null }
    return ($box.SelectedItem -split '\|')[-1]
}

function Write-Language($code) {
    if (-not (Test-Path -LiteralPath $settings)) {
        New-Item -ItemType Directory -Force -Path $settings | Out-Null
    }
    if ((Test-Path -LiteralPath $cfg) -and
        -not (Test-Path -LiteralPath "$cfg.anker-linux.orig")) {
        Copy-Item -LiteralPath $cfg -Destination "$cfg.anker-linux.orig"
    }
    Set-Content -LiteralPath $cfg -Encoding ASCII -Value @(
        '[user::general]', "language=$code")
    Set-Content -LiteralPath (Join-Path $settings 'supported_languages.txt') `
        -Encoding ASCII -Value $LANGUAGES
    $old = Join-Path $settings 'language.txt'
    if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Force }
}

# --- what to start --------------------------------------------------------
function Show-Mode {
    param($hasMod, $language)
    $form = New-Object System.Windows.Forms.Form
    $form.Text = 'Half-Life: Alyx'
    $form.ClientSize = New-Object System.Drawing.Size(400, 200)
    $form.StartPosition = 'CenterScreen'
    $form.FormBorderStyle = 'FixedDialog'
    $form.MaximizeBox = $false
    $form.MinimizeBox = $false

    $label = New-Object System.Windows.Forms.Label
    $label.Text = if ($language) { "How do you want to start? (language: $($LABELS[$language]))" } else { 'How do you want to start?' }
    $label.AutoSize = $true
    $label.Location = New-Object System.Drawing.Point(12, 12)
    $form.Controls.Add($label)

    $list = New-Object System.Windows.Forms.ListBox
    $list.Location = New-Object System.Drawing.Point(12, 40)
    $list.Size = New-Object System.Drawing.Size(376, 110)
    $list.Items.Add('vr|Start in VR (needs a headset)') | Out-Null
    if ($hasMod) {
        $list.Items.Add('novr|Start without VR (HLA-NoVR)') | Out-Null
    }
    else {
        $list.Items.Add('install|Install HLA-NoVR first') | Out-Null
    }
    $list.Items.Add('quit|Do not start') | Out-Null
    $list.SelectedIndex = if ($hasMod) { 1 } else { 0 }
    $form.Controls.Add($list)

    $ok = New-Object System.Windows.Forms.Button
    $ok.Text = 'OK'; $ok.DialogResult = 'OK'
    $ok.Location = New-Object System.Drawing.Point(232, 162)
    $form.Controls.Add($ok)
    $cancel = New-Object System.Windows.Forms.Button
    $cancel.Text = 'Cancel'; $cancel.DialogResult = 'Cancel'
    $cancel.Location = New-Object System.Drawing.Point(315, 162)
    $form.Controls.Add($cancel)
    $form.AcceptButton = $ok
    $form.CancelButton = $cancel
    if ($form.ShowDialog() -eq 'OK') {
        return ($list.SelectedItem -split '\|')[0]
    }
    return 'quit'
}

function Install-Mod {
    $answer = [System.Windows.Forms.MessageBox]::Show(
        "HLA-NoVR is not installed. Download it now?`n$NOVR_URL`nAbout 130 MB.",
        'Half-Life: Alyx', 'YesNo', 'Question')
    if ($answer -ne 'Yes') { return $false }

    $installer = Join-Path $PSScriptRoot 'install-half-life-alyx-novr.ps1'
    if (-not (Test-Path -LiteralPath $installer)) {
        Say "install-half-life-alyx-novr.ps1 is missing next to this script."
        return $false
    }
    $cache = Join-Path $env:LOCALAPPDATA 'ankergames-linux'
    New-Item -ItemType Directory -Force -Path $cache | Out-Null
    $zip = Join-Path $cache 'HLA-NoVR-steam_deck.zip'
    if (-not (Test-Path -LiteralPath $zip)) {
        try {
            [Net.ServicePointManager]::SecurityProtocol = 'Tls12'
            Invoke-WebRequest -Uri $NOVR_URL -OutFile "$zip.part" -UseBasicParsing
            Move-Item -LiteralPath "$zip.part" -Destination $zip -Force
        }
        catch {
            Say "Download failed: $NOVR_URL`n$($_.Exception.Message)"
            return $false
        }
    }
    try {
        & $installer -GameDir $game -Source $zip | Out-Host
    }
    catch {
        Say "The installer failed: $($_.Exception.Message)"
        return $false
    }
    if (-not (Test-Path -LiteralPath (Join-Path $game 'novr\pak01_dir.vpk'))) {
        Say 'The installer finished, but novr\pak01_dir.vpk is still missing.'
        return $false
    }
    return $true
}

# --- ask ------------------------------------------------------------------
$choice = $Mode
if ($lang) {
    $picked = Show-Language $lang
    if (-not $picked) { exit 0 }
    if ($picked -ne $lang) {
        Write-Language $picked
        $lang = $picked
    }
}
while (-not $choice) {
    $answer = Show-Mode $novr $lang
    switch ($answer) {
        { $_ -in 'vr', 'novr', 'quit' } { $choice = $answer }
        'install' {
            if (Install-Mod) { $novr = $true }
            else { exit 1 }
        }
        default { exit 0 }
    }
}
if ($choice -eq 'quit') { exit 0 }
Set-Content -LiteralPath $stateFile -Encoding ASCII -Value $choice

$arguments = @()
if ($choice -eq 'novr') { $arguments += $NOVR_FLAGS }
$workdir = Join-Path $game 'bin\win64'

if ($DryRun) {
    Write-Output ("command: `"$exe`" " + ($arguments -join ' '))
    exit 0
}
if ($arguments.Count -gt 0) {
    Start-Process -FilePath $exe -ArgumentList $arguments -WorkingDirectory $workdir
}
else {
    Start-Process -FilePath $exe -WorkingDirectory $workdir
}
