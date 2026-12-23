# SPDX-License-Identifier: MIT
[CmdletBinding(PositionalBinding = $false)]
param(
    [ValidateNotNullOrEmpty()][string]$Serial,
    [ValidateNotNullOrEmpty()][string]$RootfsImage,
    [ValidateNotNullOrEmpty()][string]$DataImage,
    [ValidateNotNullOrEmpty()][string]$Sha256File,
    [ValidatePattern('\A[1-9][0-9]*[KMG]?\z')][string]$SparseSize = '256M',
    [switch]$Execute,
    [switch]$SkipDeviceCheck,
    [switch]$DryRun,
    [switch]$ForceConfirm
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/fastboot.ps1"

if ($Execute -and $DryRun) { throw 'Choose either -Execute or -DryRun.' }
if ($Execute -and $SkipDeviceCheck) { throw '-SkipDeviceCheck is only for offline previews.' }
if ($Execute -and !$Serial) { throw '-Execute requires -Serial.' }
if ($Serial) { Assert-DeviceSerial $Serial }
if (!$RootfsImage -and !$DataImage) { throw 'Specify -RootfsImage or -DataImage.' }

function Assert-LinuxPartition {
    param([string]$Partition)
    $protected = @(
        'boot_a', 'boot_b', 'init_boot_a', 'vendor_boot_a', 'abl', 'xbl', 'tz', 'hyp',
        'persist', 'modem', 'userdata', 'macos', 'macos_esp', 'macos_nvram'
    )
    if ($Partition -in $protected -or $Partition -cnotin 'linux_rootfs', 'linux_data') {
        throw 'Refusing to target a non-Linux partition.'
    }
}

function Read-Checksums {
    param([string]$Path)
    $sums = @{}
    foreach ($line in (Get-Content -LiteralPath $Path -Encoding UTF8)) {
        if ($line -match '^\s*(#|$)') { continue }
        if ($line -notmatch '^([0-9a-f]{64})[ \t]+\*?(?:\./)?(.+)$') {
            throw 'Malformed SHA256SUMS entry.'
        }
        $name = $Matches[2]
        if ($sums.ContainsKey($name)) { throw 'Duplicate SHA256SUMS entry.' }
        $sums[$name] = $Matches[1]
    }
    return $sums
}

function Get-ImageFormat {
    param([IO.FileStream]$Stream, [string]$Partition, [switch]$ForWrite)
    if (!$Stream.Length) { throw "Empty image for $Partition." }
    $reader = [IO.BinaryReader]::new($Stream, [Text.Encoding]::ASCII, $true)
    try {
        # Android sparse magic 0xED26FF3A, little endian.
        if ($Stream.Length -ge 4 -and $reader.ReadUInt32() -eq 0xED26FF3AL) {
            # Check the v1 header and minimum space for chunk headers before erase.
            if (!$ForWrite) { return 'Android sparse (magic only)' }
            if ($Stream.Length -lt 28) { throw "Truncated Android sparse header for $Partition." }
            $major = $reader.ReadUInt16()
            $null = $reader.ReadUInt16() # minor version
            $headerSize = $reader.ReadUInt16()
            $chunkHeaderSize = $reader.ReadUInt16()
            $blockSize = $reader.ReadUInt32()
            $blocks = $reader.ReadUInt32()
            $chunks = $reader.ReadUInt32()
            if ($major -ne 1 -or $headerSize -lt 28 -or $chunkHeaderSize -lt 12 -or
                !$blockSize -or $blockSize % 4 -or !$blocks -or !$chunks -or
                $Stream.Length -lt ($headerSize + [long]$chunks * $chunkHeaderSize)) {
                throw "Invalid Android sparse header for $Partition."
            }
            return 'Android sparse'
        }
        if ($Partition -ceq 'linux_rootfs' -and $Stream.Length -ge 0x43A) {
            $Stream.Position = 0x438
            if ($reader.ReadUInt16() -eq 0xEF53) { return 'ext4' }
        }
        if ($Partition -ceq 'linux_data' -and $Stream.Length -ge 0x10048) {
            $Stream.Position = 0x10040
            if ([Text.Encoding]::ASCII.GetString($reader.ReadBytes(8)) -ceq '_BHRfS_M') {
                return 'Btrfs'
            }
        }
        throw "Wrong image magic for $Partition."
    } finally {
        $reader.Dispose()
        $Stream.Position = 0
    }
}

# No caller-supplied partition or free-form fastboot arguments. Publish boot
# files last when both images are supplied.
$targets = [ordered]@{ linux_data = $DataImage; linux_rootfs = $RootfsImage }
if ($Execute) { Test-Bootloader -Serial $Serial }
if ($Sha256File) { $sums = Read-Checksums $Sha256File }
$streams = @()
$commands = @()
try {
    if (!$Execute) {
        Write-Host 'DRY RUN. No device access. Set $serial to the target USB serial if omitted.'
    }
    foreach ($partition in $targets.Keys) {
        $path = $targets[$partition]
        if (!$path) { continue }
        Assert-LinuxPartition $partition
        $file = Get-Item -LiteralPath $path -Force
        if ($file -isnot [IO.FileInfo]) { throw 'Expected a regular image file.' }
        # Keep each validated file open against writes/replacement until done.
        $stream = [IO.File]::Open($file.FullName, 'Open', 'Read', 'Read')
        $streams += $stream
        $format = Get-ImageFormat $stream $partition -ForWrite:$Execute
        $hash = (Get-FileHash -InputStream $stream -Algorithm SHA256).Hash
        if ($Sha256File) {
            if (!$sums.ContainsKey($file.Name)) { throw "Missing SHA-256 for $partition." }
            if ($sums[$file.Name] -ne $hash) { throw "SHA-256 mismatch for $partition." }
        }
        Write-Host "$partition ($format, $($stream.Length) bytes) SHA-256 $hash"
        $commands += ,@('-s', $Serial, 'erase', $partition)
        $commands += ,@('-s', $Serial, '-S', $SparseSize, 'flash', $partition, $file.FullName)
    }

    Write-Host 'WARNING: Erase destroys all existing data on the listed partitions.'
    Write-Host 'Recovery: boot_a and UniXNU stay intact. Select ColorOS or macOS,'
    Write-Host 'or use fastboot boot installer.img with the upstream installer.'
    foreach ($command in $commands) {
        # Quote literal paths for PowerShell, including embedded apostrophes.
        $preview = foreach ($arg in $command) {
            if (!$arg) { '$serial' }
            elseif ($arg -match '\A[A-Za-z0-9_.-]+\z') { $arg }
            else { "'" + $arg.Replace("'", "''") + "'" }
        }
        Write-Host "fastboot $($preview -join ' ')"
    }
    if (!$Execute) { return }
    if (!$ForceConfirm -and (Read-Host 'Type YES to erase and flash the listed partitions') -cne 'YES') {
        throw 'Confirmation declined. Nothing written.'
    }
    foreach ($command in $commands) {
        Invoke-Fastboot -Arguments $command
    }
} finally {
    foreach ($stream in $streams) { $stream.Dispose() }
}
