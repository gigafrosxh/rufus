$ErrorActionPreference = 'Stop'
if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') {
    $platform = 'arm64'
    $expected = 'fbbb2f83228b5130978c17051a9a18e72ea169426cc547de1a17f6cde707561f'
} else {
    $platform = 'x64'
    $expected = '67a8e1d39421a5ef5309c7017327c6a70ea6215a0e56e47ec22a7e9ec3b914e6'
}
$version = '0.8.0'
$directory = Join-Path $env:LOCALAPPDATA "RufusAssistant\WinAppCli\$version"
$exe = Join-Path $directory 'winapp.exe'
if (Test-Path -LiteralPath $exe -PathType Leaf) { return }
$archive = [System.IO.Path]::Combine([System.IO.Path]::GetTempPath(), "RufusWinApp-$([guid]::NewGuid()).zip")
try {
    Invoke-WebRequest "https://github.com/microsoft/WinAppCli/releases/download/v$version/winappcli-$platform.zip" -OutFile $archive -TimeoutSec 90
    if ((Get-FileHash -LiteralPath $archive).Hash.ToLowerInvariant() -ne $expected) {
        throw 'Die Prüfsumme von WinApp CLI stimmt nicht.'
    }
    Expand-Archive -LiteralPath $archive -DestinationPath $directory
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'WinApp CLI konnte nicht installiert werden.' }
} finally {
    if (Test-Path -LiteralPath $archive) { Remove-Item -LiteralPath $archive }
}
