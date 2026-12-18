# Create a desktop shortcut "Steam Family Panel.lnk" pointing to start_panel.vbs (ASCII only - safe for PowerShell 5.1)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$vbs = Join-Path $root 'start_panel.vbs'
if (-not (Test-Path $vbs)) { throw "start_panel.vbs not found: $vbs" }

$desktop = [Environment]::GetFolderPath('Desktop')
$lnk = Join-Path $desktop 'Steam Family Panel.lnk'

$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnk)
$sc.TargetPath = 'wscript.exe'
$sc.Arguments = '"' + $vbs + '"'
$sc.WorkingDirectory = $root
$sc.Description = 'Steam Family Panel - start local web panel'
$sc.Save()

Write-Host "Shortcut created: $lnk"
