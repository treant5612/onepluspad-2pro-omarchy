<!-- SPDX-License-Identifier: MIT -->
# Windows 11 与 WSL2 / Windows 11 and WSL2

**仅供离线检查和已有镜像的写入预览。尚无真机验证。** 本分支不提供安装镜像。先读[安装前提](../../docs/INSTALL.md)和[安全规则](../../AGENTS.md)。仅适用于已安装 UniXNU 和 `android-linux-macos` 布局的 OPD2413（16 GB + 512 GB）。

**Offline checks only so far.** This branch supplies no installable images. Read the [prerequisites](../../docs/INSTALL.md) and [safety rules](../../AGENTS.md). Use only with an OPD2413 (16 GB + 512 GB) that already has UniXNU and the `android-linux-macos` layout.

## 1. 检查主机与设备 / Check the host and device

在 Windows 安装 Git、Android SDK Platform-Tools（将 `adb` 和 `fastboot` 加入 PATH）和适用的 Google USB 驱动。用 `wsl --list --verbose` 确认已注册 WSL2 发行版。在仓库根目录运行 Windows PowerShell 5.1 或 PowerShell 7+。

Install Git, Android SDK Platform-Tools (`adb` and `fastboot` on PATH) and the appropriate Google USB driver. Verify a version 2 distribution with `wsl --list --verbose`. Run these commands from the repository root in Windows PowerShell 5.1 or PowerShell 7+.

```powershell
.\installer\host-win\preflight-check.ps1
$serial = Read-Host 'USB serial from fastboot devices'
.\installer\host-win\preflight-check.ps1 -CheckDevice -Serial $serial
```

第一条只报告工具、WSL 发行版和当前盘可用空间。缺少工具时会警告。可用 `-MinimumFreeGiB` 指定空间下限。第二次检查只读。单设备时可省略 `-Serial`。核对产品名，确认处于 bootloader fastboot（`is-userspace=no`）、A 槽（`current-slot=a`）、已解锁（`unlocked=yes`）。

The first check reports tools, WSL availability and current-drive space. Missing tools produce warnings. Set a space requirement with `-MinimumFreeGiB`. The read-only device check allows automatic selection of a single device. Verify the reported product yourself. It requires bootloader fastboot, slot A and an unlocked bootloader.

## 2. 本地固件 / Local firmware

在 WSL2 中从仓库根目录按[固件说明](../../firmware/README.md)准备有权使用的官方 ROM 或本机提取文件。M1 的 `firmware/build-local-firmware-pkg.sh` 合入后，用 Bash 按其参数说明生成 `opd2413-firmware`，先核对清单中的大小和 SHA-256。请勿上传固件、包或含固件的镜像。

In WSL2, follow the [firmware guide](../../firmware/README.md) with an authorized ROM or your own device files. Once the M1 builder is present, run `bash firmware/build-local-firmware-pkg.sh` from the repository root with its documented inputs. Verify sizes and SHA-256 in the manifest. Keep `opd2413-firmware` and images containing firmware local.

## 3. 预览与写入 / Preview and flash

**写入会清空所选分区，包括已有 Linux 数据和快照。** 先在设备外备份数据、GPT 和启动分区。核对分区名、容量、镜像来源和用途。只提供需要写入的镜像。两者都指定时先写 `linux_data`（Btrfs 系统与用户数据），再写 `linux_rootfs`（ext4 启动文件）。

**Each selected partition is erased, including any Linux data and snapshots on it.** Back up data, GPT and boot partitions off-device. Check the layout, capacities and image provenance manually. Supply either image or both. With both, Btrfs system and user data go first, then the ext4 boot files.

```powershell
$images = @{
    RootfsImage = '.\out\linux_rootfs.img'
    DataImage   = '.\out\linux_data.img'
    Sha256File  = '.\out\SHA256SUMS'
}
.\installer\host-win\flash-linux-partitions.ps1 @images -Serial $serial -DryRun
```

默认预览不连接设备。检查目标、字节数、SHA-256、恢复方式和命令。可选的 `-Sha256File` 使用 `sha256sum` 格式，每个所选文件的文件名必须有且只有一条记录。预览只识别 Android sparse 魔数，写入前还检查 v1 文件头。两者均无法判断内部文件系统。分享输出前请删除序列号和本机路径。

Preview is the default and never contacts fastboot. Review targets, sizes, hashes, recovery and commands. The optional trusted `SHA256SUMS` must list each selected basename exactly once in `sha256sum` format. Preview checks Android sparse magic. Execution also checks the v1 header. Neither identifies the enclosed filesystem. Redact serials and local paths before sharing output.

仅在设备所有者确认本次操作后执行下行，复核后输入大写 `YES`。默认分块为 `256M`。仅限离线预览使用 `-SkipDeviceCheck`。自动化参数 `-ForceConfirm` 仅跳过输入确认，仍须事先取得本次授权。

Run the following only with the owner's approval for this operation. Recheck the plan and type `YES`. The default `-SparseSize` is `256M`. Execution requires `-Serial` and rejects `-SkipDeviceCheck`. For preauthorized automation, `-ForceConfirm` skips only the prompt.

```powershell
.\installer\host-win\flash-linux-partitions.ps1 @images -Serial $serial -Execute
```

## 4. 安全与恢复 / Safety and recovery

不要改 GPT、切槽、关闭 `ufs-guard` 或写入其他分区。严禁擦除 `boot_a`。脚本保留 UniXNU 和原厂引导链。失败后立即停止，已擦除的数据不会自动恢复。可从 UniXNU 选择 ColorOS 或 macOS，或在仅连接目标设备时用上游的 `fastboot boot installer.img` 临时启动安装环境。

Never change GPT or the active slot, disable `ufs-guard`, erase `boot_a` or write any other partition. UniXNU and the OEM boot chain remain intact. Failure stops the script without rolling back erased data. Choose ColorOS or macOS in UniXNU, or connect only the target and use `fastboot boot installer.img` with the upstream recovery image. Booting the installer does not restore Linux data.
