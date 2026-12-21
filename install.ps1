param([switch]$DesktopShortcut)
$ErrorActionPreference = 'Stop'
$taskVenv = Join-Path $PSScriptRoot '.venv'
if (-not (Test-Path -LiteralPath (Join-Path $taskVenv 'Scripts\python.exe'))) {
    if (Get-Command py.exe -ErrorAction SilentlyContinue) {
        & py.exe -3 -m venv $taskVenv
    } else {
        & python -m venv $taskVenv
    }
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.11 or newer is required.' }
}
$taskPython = Join-Path $taskVenv 'Scripts\python.exe'
& $taskPython -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
if ($DesktopShortcut) {
    $taskShell = New-Object -ComObject WScript.Shell
    $taskLink = $taskShell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Local Model Overlay.lnk'))
    $taskLink.TargetPath = Join-Path $taskVenv 'Scripts\pythonw.exe'
    $taskLink.Arguments = '"' + (Join-Path $PSScriptRoot 'main.py') + '"'
    $taskLink.WorkingDirectory = $PSScriptRoot
    $taskLink.IconLocation = (Join-Path $PSScriptRoot 'icon.ico') + ',0'
    $taskLink.Save()
}
Write-Host 'Ready. Run start.ps1.'
