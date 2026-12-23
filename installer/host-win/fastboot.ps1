# SPDX-License-Identifier: MIT
# Shared by the read-only preflight and the flasher. Keep device discovery here.

function Assert-DeviceSerial {
    param([string]$Serial)
    if ($Serial -cnotmatch '\A[A-Za-z0-9][A-Za-z0-9._-]*\z') {
        throw 'Specify a single USB device with -Serial.'
    }
}

function Invoke-Fastboot {
    param([string[]]$Arguments)
    # Windows PowerShell wraps native stderr (including successful getvar)
    # in ErrorRecord objects. Check the process exit code independently.
    $command = Get-Command fastboot.exe -ErrorAction Stop
    $ErrorActionPreference = 'Continue'
    $PSNativeCommandUseErrorActionPreference = $false
    $global:LASTEXITCODE = $null
    $output = & $command @Arguments 2>&1
    $lines = @(foreach ($line in $output) { $line.ToString() -split '\r?\n' })
    # fetch:super may report "Failed to fetch ..." before a successful flash.
    if ($LASTEXITCODE -ne 0 -or ($lines -cmatch '^\s*FAILED\b')) {
        foreach ($line in $lines) { Write-Host $line }
        throw "fastboot failed (exit $LASTEXITCODE). Stopping immediately."
    }
    $lines
}

function Test-Bootloader {
    param([string]$Serial, [hashtable]$MockVars)

    if ($null -eq $MockVars) {
        $devices = @(foreach ($line in (Invoke-Fastboot -Arguments @('devices'))) {
            if ($line -cmatch '^\s*(\S+)\s+fastboot\s*$') { $Matches[1] }
        })
        if (!$devices.Count) { throw 'No fastboot device found. Check USB and the driver.' }
        if (!$Serial) {
            if ($devices.Count -ne 1) { throw 'Multiple fastboot devices. Specify -Serial.' }
            $Serial = $devices[0]
        }
        Assert-DeviceSerial $Serial
        if (@($devices -ceq $Serial).Count -ne 1) {
            throw 'The selected -Serial must match exactly one fastboot device.'
        }
    }

    $values = @{}
    foreach ($key in 'is-userspace', 'current-slot', 'unlocked', 'product') {
        if ($null -ne $MockVars) {
            $values[$key] = [string]$MockVars[$key]
        } else {
            $lines = Invoke-Fastboot -Arguments @('-s', $Serial, 'getvar', $key)
            foreach ($line in $lines) {
                if ($line -cmatch "^\s*(?:\(bootloader\)\s*)?${key}:\s*(\S+)\s*$") {
                    if ($values.ContainsKey($key)) { throw "Ambiguous fastboot variable: $key" }
                    $values[$key] = $Matches[1]
                }
            }
        }
        if ([string]::IsNullOrWhiteSpace($values[$key])) { throw "Missing fastboot variable: $key" }
    }
    if ($values['is-userspace'] -cne 'no') { throw 'is-userspace must be no. Leave fastbootd.' }
    if ($values['current-slot'] -cne 'a') { throw 'current-slot must be a. Do not switch slots.' }
    if ($values['unlocked'] -cne 'yes') { throw 'unlocked must be yes.' }
    Write-Host "Bootloader fastboot, slot a, unlocked. Product: $($values['product'])"
}
