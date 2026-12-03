param([switch]$NoAutostart, [switch]$NoLaunch)

$ErrorActionPreference = 'Stop'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$speech = Get-ChildItem (Join-Path $env:WINDIR 'Microsoft.NET\assembly\GAC_MSIL\System.Speech') -Filter System.Speech.dll -Recurse |
    Select-Object -First 1 -ExpandProperty FullName
if (-not $speech) { throw 'Windows System.Speech wurde nicht gefunden.' }

$exe = Join-Path $PSScriptRoot 'Rufus.exe'
& $compiler /nologo /codepage:65001 /target:winexe /optimize+ "/out:$exe" "/reference:$speech" /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.Security.dll /reference:System.Web.Extensions.dll (Join-Path $PSScriptRoot 'Rufus.cs') (Join-Path $PSScriptRoot 'Microphone.cs') (Join-Path $PSScriptRoot 'GeminiSession.cs') (Join-Path $PSScriptRoot 'WindowActions.cs')
if ($LASTEXITCODE -ne 0) { throw 'Rufus konnte nicht gebaut werden.' }

if (-not $NoAutostart) {
    $startup = [Environment]::GetFolderPath('Startup')
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut((Join-Path $startup 'Rufus.lnk'))
    $shortcut.TargetPath = $exe
    $shortcut.Arguments = '--background'
    $shortcut.WorkingDirectory = $PSScriptRoot
    $shortcut.Description = 'Rufus-Sprachassistent beim Windows-Login starten'
    $shortcut.Save()
}
if (-not $NoLaunch) {
    Start-Process -FilePath $exe -ArgumentList '--background' -WindowStyle Hidden
}
