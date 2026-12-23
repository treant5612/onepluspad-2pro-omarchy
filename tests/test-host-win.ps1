# SPDX-License-Identifier: MIT
[CmdletBinding()]
param()

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
$hostDir = Join-Path (Split-Path $PSScriptRoot) 'installer/host-win'
$preflight = Join-Path $hostDir 'preflight-check.ps1'
$flasher = Join-Path $hostDir 'flash-linux-partitions.ps1'

function Assert-True {
    param([bool]$Condition, [string]$Message)
    if (!$Condition) { throw $Message }
}

function Assert-Rejected {
    param([scriptblock]$Action, [string]$Pattern)
    try { & $Action *> $null }
    catch {
        if ($_.Exception.Message -match $Pattern -or $_.FullyQualifiedErrorId -match $Pattern) { return }
        throw
    }
    throw "Expected rejection matching $Pattern"
}

$scripts = @(Get-ChildItem -LiteralPath $hostDir, $PSScriptRoot -Recurse -Force -File -Filter '*.ps1')
foreach ($scriptFile in $scripts) {
    $tokens = $null
    $parseErrors = $null
    $null = [System.Management.Automation.Language.Parser]::ParseFile(
        $scriptFile.FullName, [ref]$tokens, [ref]$parseErrors)
    if ($parseErrors.Count) { throw "Syntax error in $($scriptFile.Name): $($parseErrors[0].Message)" }
}
Write-Output "ok: PowerShell syntax ($($scripts.Count) scripts)"

$patterns = @(
    '(?:[A-Z]:[\\/]|[\\/]home[\\/][\w.-]+|\bUsers[\\/])',
    '\b(?:adb|fastboot)(?:\.exe)?\s+-s\s+["'']?[a-z0-9._-]+',
    '(?:-Serial\s+|\$serial\s*=\s*["''])["'']?[a-z0-9][a-z0-9._-]{5,}\b',
    '(?<![\da-f:])(?:[\da-f]{2}:){5}[\da-f]{2}(?![\da-f:])',
    '(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))(?:\.\d{1,3}){2}(?![\d.])'
)
$utf8 = [Text.UTF8Encoding]::new($false, $true)
$files = @(Get-ChildItem -LiteralPath $hostDir -Recurse -Force -File) + @(Get-Item $PSCommandPath)
foreach ($file in $files) {
    $content = $utf8.GetString([IO.File]::ReadAllBytes($file.FullName))
    if ($file.Extension -notin '.ps1', '.md' -or $content -match '[\x00-\x08\x0B\x0C\x0E-\x1F]') {
        throw "Unexpected file type or binary content in $($file.Name)"
    }
    foreach ($pattern in $patterns) {
        if ($content -match $pattern) { throw "Private path or identifier in $($file.Name)" }
    }
}
Write-Output 'ok: host files contain only text and no forbidden identifiers'

# Shadow both spellings and isolate PATH before any simulated device calls.
$serial = [guid]::NewGuid().ToString('N')
$good = @{ 'is-userspace' = 'no'; 'current-slot' = 'a'; unlocked = 'yes'; product = 'mock' }
$mock = @{
    Calls = [Collections.Generic.List[string]]::new()
    Devices = @("$serial fastboot")
    Vars = $good.Clone()
    FailAt = ''
    FlashOutput = @()
    FlashExit = 0
}
function fastboot.exe {
    $mock.Calls.Add(($args -join ' '))
    $global:LASTEXITCODE = 0
    if ($args[0] -eq 'devices') { return $mock.Devices }
    if ($args[0] -cne '-s' -or $args[1] -cne $serial) { throw 'Unexpected device selection' }
    if ($args[2] -eq $mock.FailAt) { $global:LASTEXITCODE = 1; return }
    if ($args[2] -eq '-S') {
        foreach ($line in $mock.FlashOutput) { Write-Error $line }
        $global:LASTEXITCODE = $mock.FlashExit
        return
    }
    if ($args[2] -eq 'getvar') {
        $key = $args[3]
        "(bootloader) $($key): $($mock.Vars[$key])"
        'Finished. Total time: 0.001s'
    }
}
Set-Alias -Name fastboot -Value fastboot.exe -Scope Script
function Read-Host { return 'no' }

function Assert-Calls {
    param([string[]]$Expected, [string]$Message)
    Assert-True (($mock.Calls -join '|') -ceq ($Expected -join '|')) $Message
    $mock.Calls.Clear()
}

$oldPath = $env:PATH
$tempDir = Join-Path $env:TEMP ('host-win-' + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $tempDir
try {
    $report = (& $preflight *>&1 | Out-String)
    foreach ($item in 'fastboot', 'adb', 'git', 'wsl', 'Free on current drive') {
        Assert-True ($report -match $item) "Missing preflight result: $item"
    }
    Assert-Calls @() 'Host checks contacted fastboot'
    Write-Output 'ok: host-only preflight'

    $env:PATH = $tempDir
    & $preflight -CheckDevice -MockVars $good *> $null
    foreach ($key in $good.Keys) {
        $bad = $good.Clone()
        $bad[$key] = 'invalid'
        if ($key -eq 'product') { $bad.Remove($key) }
        Assert-Rejected { & $preflight -CheckDevice -MockVars $bad } $key
    }
    Assert-Calls @() 'MockVars contacted fastboot'
    $mock.Devices = @()
    Assert-Rejected { & $preflight -CheckDevice } 'No fastboot device'
    $mock.Devices = @("$serial fastboot", "$([guid]::NewGuid().ToString('N')) fastboot")
    Assert-Rejected { & $preflight -CheckDevice } 'Multiple.*-Serial'
    Assert-Rejected { & $preflight -CheckDevice -Serial ([guid]::NewGuid().ToString('N')) } 'exactly one'
    $mock.Calls.Clear()
    & $preflight -CheckDevice -Serial $serial *> $null
    $queries = @('devices')
    foreach ($key in 'is-userspace', 'current-slot', 'unlocked', 'product') {
        $queries += "-s $serial getvar $key"
    }
    Assert-Calls $queries 'Unexpected preflight commands'
    $mock.Devices = @("$serial fastboot")
    & $preflight -CheckDevice *> $null
    Assert-Calls $queries 'Single-device selection failed'
    Write-Output 'ok: read-only device selection and bootloader checks'

    $root = Join-Path $tempDir "boot files' test.img"
    $data = Join-Path $tempDir 'data.img'
    $sparse = Join-Path $tempDir 'sparse.img'
    $badFile = Join-Path $tempDir 'bad.img'
    $manifest = Join-Path $tempDir 'SHA256SUMS'
    $bytes = [byte[]]::new(0x43A)
    $bytes[0x438] = 0x53
    $bytes[0x439] = 0xEF
    [IO.File]::WriteAllBytes($root, $bytes)
    $bytes = [byte[]]::new(0x10048)
    [Text.Encoding]::ASCII.GetBytes('_BHRfS_M').CopyTo($bytes, 0x10040)
    [IO.File]::WriteAllBytes($data, $bytes)
    [IO.File]::WriteAllBytes($sparse, [byte[]](0x3A, 0xFF, 0x26, 0xED))
    $plan = (& $flasher -RootfsImage $root -DataImage $data 6>&1 | Out-String)
    foreach ($term in 'DRY RUN', 'ext4', 'Btrfs', 'fastboot boot installer.img', 'boot_a',
        'erase linux_data', 'erase linux_rootfs', '-S 256M flash linux_rootfs', "files'' test.img") {
        Assert-True ($plan.Contains($term)) "Missing preview detail: $term"
    }
    & $flasher -DryRun -RootfsImage $sparse -SkipDeviceCheck *> $null
    & $flasher -DataImage $sparse -Serial $serial *> $null
    [IO.File]::WriteAllBytes($badFile, [byte[]]::new(0))
    Assert-Rejected { & $flasher -DataImage $badFile } 'Empty image'
    [IO.File]::WriteAllBytes($badFile, [byte[]]::new(0x10048))
    Assert-Rejected { & $flasher -RootfsImage $badFile } 'Wrong image magic'
    Assert-Rejected { & $flasher -DataImage $badFile } 'Wrong image magic'
    Assert-Rejected { & $flasher -RootfsImage $data } 'Wrong image magic'
    Assert-Rejected { & $flasher -DataImage $root } 'Wrong image magic'
    Write-Output 'ok: ext4, Btrfs, Android sparse, empty and wrong-magic images'

    $rootSum = (Get-FileHash -LiteralPath $root).Hash.ToLowerInvariant() + '  ' + [IO.Path]::GetFileName($root)
    $dataSum = (Get-FileHash -LiteralPath $data).Hash + ' *data.img'
    $both = @{ RootfsImage = $root; DataImage = $data; Sha256File = $manifest }
    Set-Content -LiteralPath $manifest -Encoding ASCII -Value $rootSum, $dataSum
    & $flasher @both *> $null
    Set-Content -LiteralPath $manifest -Encoding ASCII -Value $dataSum
    Assert-Rejected { & $flasher @both } 'Missing SHA-256'
    Set-Content -LiteralPath $manifest -Encoding ASCII -Value $dataSum, $dataSum
    Assert-Rejected { & $flasher @both } 'Duplicate'
    Set-Content -LiteralPath $manifest -Encoding ASCII -Value $dataSum, ($rootSum -replace '^.{64}', ('0' * 64))
    Assert-Rejected { & $flasher @both } 'SHA-256 mismatch'
    Assert-Calls @() 'Dry run invoked fastboot'
    Write-Output 'ok: SHA256SUMS validation and zero fastboot calls during previews'

    Assert-Rejected { & $flasher -RootfsImage $root -Execute } 'requires -Serial'
    Assert-Rejected { & $flasher -DataImage $data -Execute -Serial $serial -SkipDeviceCheck } 'offline previews'
    Assert-Rejected { & $flasher -DataImage $data -Execute -Serial $serial -DryRun } 'Choose either'
    Assert-Rejected { & $flasher -RootfsImage $root -Partition boot_a } 'NamedParameterNotFound'
    Assert-Rejected { & $flasher -RootfsImage $root -SparseSize '1M erase boot_a' } 'Validation'
    Assert-Calls @() 'Invalid parameters reached fastboot'
    $executeArgs = @{ Execute = $true; Serial = $serial; ForceConfirm = $true }
    Assert-Rejected { & $flasher -DataImage $sparse @executeArgs } 'Truncated Android sparse'
    Assert-Calls $queries 'Wrote a truncated sparse image'
    # A v1 sparse header followed by a single FILL chunk.
    [IO.File]::WriteAllBytes($sparse, [byte[]]@(
        0x3A, 0xFF, 0x26, 0xED, 1, 0, 0, 0, 28, 0, 12, 0,
        0, 16, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0,
        0xC2, 0xCA, 0, 0, 1, 0, 0, 0, 16, 0, 0, 0, 0, 0, 0, 0
    ))
    & $flasher -DataImage $sparse @executeArgs *> $null
    Assert-Calls ($queries + @("-s $serial erase linux_data", "-s $serial -S 256M flash linux_data $sparse")) 'Sparse write sequence'
    Assert-Rejected { & $flasher @both @executeArgs } 'SHA-256 mismatch'
    Assert-Calls $queries 'Wrote before verifying all hashes'
    $mock.Vars['current-slot'] = 'b'
    Assert-Rejected { & $flasher -DataImage $data @executeArgs } 'current-slot'
    $mock.Vars = $good.Clone()
    Assert-Calls $queries 'Wrote on wrong slot'
    Assert-Rejected { & $flasher -RootfsImage $root -Serial $serial -Execute } 'Confirmation declined'
    Assert-Calls $queries 'Wrote without confirmation'
    $mock.FailAt = 'erase'
    Assert-Rejected { & $flasher -DataImage $data @executeArgs } 'fastboot failed'
    $expected = $queries + @("-s $serial erase linux_data")
    Assert-Calls $expected 'Continued after failed erase'
    $mock.FailAt = ''
    Set-Content -LiteralPath $manifest -Encoding ASCII -Value $rootSum, $dataSum
    $mock.FlashOutput = @(
        "Fetching super (offset=0, size=100000)             FAILED (fetch:super:0x00000000:0x00100000 request failed: remote: 'unknown command')",
        'Failed to fetch first 1048576 bytes of super partition',
        'Finished. Total time: 1.000s'
    )
    $report = (& $flasher @both @executeArgs -SparseSize 128M *>&1 | Out-String)
    Assert-True ($report.Contains('Failed to fetch first')) 'Lost fetch:super warning'
    $throughData = $expected + @("-s $serial -S 128M flash linux_data $data")
    $expected = $throughData + @("-s $serial erase linux_rootfs", "-s $serial -S 128M flash linux_rootfs $root")
    Assert-Calls $expected 'Unexpected write sequence'
    foreach ($code in 0, -1073740791) {
        $mock.FlashExit = $code
        $diagnostic = if ($code -eq 0) { '  FAILED (remote: denied)' } else { 'Sending stopped' }
        $mock.FlashOutput = @('Sending data', $diagnostic)
        $messages = [Collections.Generic.List[string]]::new()
        try {
            & $flasher @both @executeArgs -SparseSize 128M *>&1 | ForEach-Object { $messages.Add($_.ToString()) }
            throw 'Expected fastboot failure'
        } catch {
            Assert-True ($_.Exception.Message.Contains("fastboot failed (exit $code)")) 'Wrong failure or exit code'
        }
        foreach ($line in $mock.FlashOutput) {
            Assert-True ($messages.Contains($line)) 'Missing fastboot diagnostics before failure'
        }
        Assert-Calls $throughData 'Continued after failed data flash'
    }
    Write-Output 'ok: fetch:super warnings, zero-exit FAILED and nonzero exit diagnostics'
    Write-Output 'ok: mocked execution guards, confirmation, abort and partition allowlist'
} finally {
    $env:PATH = $oldPath
    Remove-Item -LiteralPath $tempDir -Recurse -Force
}
Write-Output 'All Windows host checks passed.'
