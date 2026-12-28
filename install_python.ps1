# Downloads Python from python.org and installs it for this Windows user only. Asks first.
param([switch]$DownloadOnly)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.Windows.Forms
function Show-Box($text, $buttons, $icon) { [System.Windows.Forms.MessageBox]::Show($text, 'GroupGPT', $buttons, $icon) }
if (-not $DownloadOnly) {
    if ((Show-Box "GroupGPT needs Python, which is free (about 25 MB).`n`nDownload it from python.org and install it now?" 'YesNo' 'Question') -ne 'Yes') { exit 1 }
}
$file = Join-Path $env:TEMP 'groupgpt-python-3.12.10-amd64.exe'
try {
    Write-Host 'Downloading Python...'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe' -OutFile $file
    $sig = Get-AuthenticodeSignature $file
    if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'Python Software Foundation') { throw 'the download is damaged or not from python.org' }
    if ($DownloadOnly) { Write-Host "signature ok: $($sig.SignerCertificate.Subject)"; exit 0 }
    Write-Host 'Installing Python...'
    $p = Start-Process $file -ArgumentList '/passive', 'InstallAllUsers=0', 'PrependPath=0', 'Include_launcher=1', 'InstallLauncherAllUsers=0', 'Include_test=0' -Wait -PassThru
    if ($p.ExitCode -ne 0) { throw "the installer stopped with code $($p.ExitCode)" }
} catch {
    if ($DownloadOnly) { Write-Host "failed: $_"; exit 1 }
    [void](Show-Box "Python couldn't be installed: $_`n`nYou can also get version 3.12 yourself from python.org, then open GroupGPT again." 'OK' 'Error')
    exit 1
} finally { Remove-Item $file -ErrorAction SilentlyContinue }
