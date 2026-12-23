# SPDX-License-Identifier: MIT
[CmdletBinding(PositionalBinding = $false)]
param(
    [switch]$CheckDevice,
    [ValidateNotNullOrEmpty()][string]$Serial,
    [ValidateNotNull()][hashtable]$MockVars,
    [ValidateRange(0, 2147483647)][int]$MinimumFreeGiB = 0
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/fastboot.ps1"

if (!$CheckDevice -and ($Serial -or $null -ne $MockVars)) {
    throw '-Serial and -MockVars require -CheckDevice.'
}

# Discovery only. In particular, do not start adb or contact a USB device.
foreach ($tool in 'fastboot', 'adb', 'git', 'wsl') {
    if (Get-Command "$tool.exe" -CommandType Application -ErrorAction SilentlyContinue) {
        Write-Host "$tool found"
    } else {
        Write-Warning "$tool missing from PATH"
    }
}
if (Get-Command wsl.exe -CommandType Application -ErrorAction SilentlyContinue) {
    # wsl.exe can return UTF-16 with embedded NULs in a PowerShell pipeline.
    $distros = @(wsl.exe --list --quiet 2>$null)
    if ($LASTEXITCODE -eq 0 -and (($distros -join '') -replace '\x00', '').Trim()) {
        Write-Host 'WSL distribution registered. Check version 2 with wsl --list --verbose.'
    } else {
        Write-Warning 'No WSL distribution detected for local firmware packaging.'
    }
}

$free = (Get-Location -PSProvider FileSystem).Drive.Free
if ($null -eq $free) { throw 'Cannot determine free space on the current drive.' }
Write-Host ('Free on current drive: {0:N2} GiB' -f ($free / 1GB))
if ($free -le 0 -or $free -lt ($MinimumFreeGiB * 1GB)) { throw 'Insufficient free disk space.' }

if ($CheckDevice) {
    if ($null -ne $MockVars) { Write-Host 'Mock variables only. No device queried.' }
    Test-Bootloader -Serial $Serial -MockVars $MockVars
}
