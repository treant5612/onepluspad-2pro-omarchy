# 安装

> **目前无法安装。** 本项目还没有可用的镜像或安装工具。本文只说明前提与 M2 的计划流程，不要据此操作设备。

## 安全警告

- **首次分区会清除平板上的全部用户数据。** 请先完整备份。
- **不要擦除 `boot_a`，也不要写入** ABL、XBL、TZ、HYP、`persist`、modem 等原厂分区。这可能导致无法恢复。
- **不要用 `fastboot --set-active=a` 强行切换活动槽。** 应按[上游说明](https://github.com/yzddmr6/onepluspad-2pro-macos/blob/main/docs/INSTALL.md)处理。
- **装好多系统后，不要在 ColorOS 中安装系统更新。** 更新可能使 ColorOS 无法启动，或覆盖 UniXNU。
- 固件与校准数据只能用于对应的设备，不要使用他人提取的数据。

## 前提条件

| 项目 | 要求 |
|---|---|
| 设备 | `OPD2413`，16 GB + 512 GB |
| Bootloader | 已解锁，活动槽为 A |
| 分区 | 已由 [onepluspad-2pro-macos](https://github.com/yzddmr6/onepluspad-2pro-macos) 安装 `android-linux-macos` 布局 |
| 启动菜单 | UniXNU 正常显示，macOS 与 ColorOS 均能启动 |
| 固件 | 用户自行提供有权使用的官方 ROM，或读取自己的设备 |
| 恢复 | 已备份 GPT 与 `boot_a`、`init_boot_a`、`vendor_boot_a`，并了解上游恢复流程 |

固件清单对应 ROM `OPD2413_11.C.34_1340_202607031844`，其他版本会被打包工具拒绝。

## 与 UniXNU 布局的关系

上游安装器会创建空的 `linux_rootfs`（60 GiB）和 `linux_data`（约 162 GiB）。本项目只写这两个分区：

- `linux_rootfs` 格式化为 ext4，存放 `/boot/erhai`；
- `linux_data` 格式化为 Btrfs，存放 Arch 与用户数据。

这两个分区中**已有的 Linux 系统会被清除**，因此不能与同一布局中的 Ubuntu 并存。完整布局见 [ARCHITECTURE](ARCHITECTURE.md#分区布局)。

## M2 计划流程

1. **检查**：核对型号、存储容量、活动槽、分区名与大小，任一不符即停止。
2. **准备固件**：在电脑上提取并校验固件，生成仅供本机使用的包。
3. **构建系统**：从稳定源组装 Arch Linux ARM，先写入 `[opd2413]`、`IgnorePkg` 与 `NoExtract`，再安装 Omarchy。
4. **写入数据**：用户确认后，写入 `linux_data` 与 `linux_rootfs`。
5. **发布启动文件**：检查 EFI stub、initramfs、设备树与命令行，写入 `/boot/erhai`，切换链接并执行 ext4 检查点。
6. **首次启动**：从 UniXNU 菜单手动选择 Linux，保持原默认启动项。
7. **验证**：确认图形界面启动后启动计数已清零，`ufs-guard` 生效，ColorOS 与 macOS 仍能启动。

全过程不写 `boot_a`，也不改 GPT。

## 恢复思路

- Linux 无法启动时，从 UniXNU 菜单进入 macOS 或 ColorOS，其分区不受本项目影响。
- 新内核有问题时，将 `/boot/erhai` 切回另一个 A/B 目录，并执行 ext4 检查点。
- 系统升级有问题时，回退 Btrfs 快照，并确保内核与模块版本一致。

具体命令将在 M2 真机验证后提供。
