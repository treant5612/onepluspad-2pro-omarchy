# 安装

> **完整安装流程仍待验证。** 本文说明前提与 M2 的流程设计，不要仅凭本文操作设备。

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

固件清单对应 ROM `OPD2413_11.C.34_1340_202607031844`。建议通过 [`--modem-dir`](../firmware/README.md#优先使用本机-modem_a) 提供与本机 `tz_a` 匹配的 DSP 和 SoCCP 固件，其余输入仍按清单校验。

## 与 UniXNU 布局的关系

上游安装器会创建空的 `linux_rootfs`（60 GiB）和 `linux_data`（约 162 GiB）。本项目只写这两个分区：

- `linux_rootfs` 格式化为 ext4，存放 `/boot/erhai`；
- `linux_data` 格式化为 Btrfs，存放 Arch 与用户数据。

这两个分区中**已有的 Linux 系统会被清除**，因此不能与同一布局中的 Ubuntu 并存。完整布局见 [ARCHITECTURE](ARCHITECTURE.md#分区布局)。

## M2 安装流程

公开产物不含专有固件，因此不能直接启动。固件只在用户自己的电脑上加入，含固件的镜像不得上传或分享。

```text
CI（公开）                    用户的电脑（仅限本机）                        平板
基础 rootfs ──────────┐
                      ├─→ 组装镜像 ─→ flash-linux-partitions.ps1 ─→ UniXNU 首次启动
官方 ROM ─→ 固件包 ───┘
```

| 步骤 | 工具 | 状态 |
|---|---|---|
| 1. 基础 rootfs | `installer/rootfs/build-base-rootfs.sh`、`build-rootfs.yml` | `开发中`，未完整运行 |
| 2. 固件包 | `firmware/build-local-firmware-pkg.sh` | `离线通过` |
| 3. 组装镜像 | `installer/assemble-images.sh` | 开发中 |
| 4. 写入 | `installer/host-win/flash-linux-partitions.ps1` | 未经真机验证 |
| 5. 首次启动 | UniXNU 菜单 | 待验证 |

### 1. 基础 rootfs

在 GitHub Actions 中手动运行 `Build base rootfs`，或在 ARM64 Linux 上以 root 运行：

```sh
sudo installer/rootfs/build-base-rootfs.sh --profile minimal
```

| 配置 | 内容 |
|---|---|
| `minimal` | 命令行、NetworkManager、SSH，用于首次真机启动测试 |
| `omarchy`（默认） | 另含 Hyprland 与 Omarchy 桌面 |

- **前提**：`[opd2413]` 源中须有 `linux-opd2413`。2026-12-23 查询时尚未发布，此时构建会在下载软件包前中止。
- **产物**：`out/rootfs/opd2413-<配置>-base-<版本>-aarch64` 的 `.tar.zst`、`.manifest`（软件包列表）和 `.sha256`。`publish` 默认关闭，开启后发布到 `rootfs-latest`。
- **检查**：依赖完整、`NoExtract` 生效、`pacman.conf` 规则齐全、不含原厂固件，任一不符即失败。`linux-firmware-qcom` 自带一个可再分发的 `gen80000_zap.mbn`，与原厂文件不同，只在它自己的路径上放行。
- **不含**：initramfs、pacman 密钥环、SSH 主机密钥、machine-id 和任何可登录的账户，root 已锁定。

### 2. 本地固件包

在本机从官方 ROM 生成 `opd2413-firmware`，见[固件说明](../firmware/README.md#本地生成固件包)。

### 3. 组装镜像

组装工具须在本机完成以下工作：

1. 创建 Btrfs 镜像及子卷 `@`、`@home`、`@log`、`@pkg`、`@snapshots`，与 rootfs 中的 `/etc/fstab` 一致；解包时保留属主与扩展属性。
2. 安装 `opd2413-firmware`，然后生成 initramfs。构建机不是平板，必须跳过 `autodetect`，否则会缺少平板所需的模块。
3. 创建 ext4 镜像，用 `opd2413-stage-boot --offline` 写入 `/boot/erhai`。
4. `minimal`：创建用户并写入 SSH 公钥，以及 Wi-Fi 配置，否则无法登录。`omarchy` 由首次启动时的向导创建用户。
5. 输出 `linux_data.img`、`linux_rootfs.img` 与 `SHA256SUMS`。

**Windows fastboot 推荐使用 `--sparse`。** 在 OPD2413 上，Windows `fastboot.exe 37.0.3` 写入 16 GiB 原始 `linux_data.img` 时，即使指定 `-S 256M` 也可能以 `0xC0000409` 退出。预先编码为 Android sparse v1 可避开这条转换路径。先在 Linux 或 WSL2 预检：

```sh
./installer/assemble-images.sh --base-rootfs out/base.tar.zst \
  --firmware-pkg out/opd2413-firmware-*.pkg.tar.zst --work ~/work \
  --data-size 16G --sparse --dry-run
```

正式组装的依赖和权限见[离线组装说明](../firmware/README.md#离线组装镜像)。`--sparse` 保留原始镜像，额外生成 `out/images/linux_data.sparse.img` 和 `out/images/linux_rootfs.sparse.img`。组装器按 4 KiB 块、每段最多 4 MiB 编码，纯零段使用显式填零的 FILL，其余用 RAW，避免跳过旧分区中的残留内容。展开后的逻辑大小不变。

在 Windows 预览和写入时，将 `-DataImage` 和 `-RootfsImage` 分别指向这两个 **`.sparse.img`** 文件，`-Sha256File` 指向同次组装的 `out/images/SHA256SUMS`，其中包含原始和 sparse 镜像的校验值。若复用输出目录，以本次清单为准。

### 4. 写入

> **会清除 `linux_data` 与 `linux_rootfs` 中的全部数据。** 不写其他分区，不改 GPT，不切换活动槽。

先运行 `preflight-check.ps1`，再用 `flash-linux-partitions.ps1` 预览，核对无误后才加 `-Execute`。步骤见 [Windows 说明](../installer/host-win/README.md)。

### 5. 首次启动

从 UniXNU 菜单手动选择 Linux，保持原默认启动项。首次启动时：

- `opd2413-firstboot-resize.service` 将两个文件系统扩展到分区大小，并执行 ext4 检查点。只扩展文件系统，不改分区表；失败时下次启动重试。
- `opd2413-firstboot-keyring.service` 生成本机的 pacman 密钥环，完成前不能安装软件包。
- `omarchy` 在 tty1 询问用户名与密码，需要键盘，然后进入登录界面。

`minimal` 没有图形界面，不会自动清零 UniXNU 的启动计数。确认系统正常后手动运行 `sudo boot-switch clear-attempts`。

### 6. 验证

- `omarchy` 进入图形界面后启动计数已清零；
- `/usr/lib/opd2413/ufs-guard status` 显示的分区权限与 [AGENTS.md](../AGENTS.md#1-设备安全红线) 一致；
- ColorOS 与 macOS 仍能启动。

## 恢复思路

- Linux 无法启动时，从 UniXNU 菜单进入 macOS 或 ColorOS，其分区不受本项目影响。
- 新内核有问题时，将 `/boot/erhai` 切回另一个 A/B 目录，并执行 ext4 检查点。
- 系统升级有问题时，回退 Btrfs 快照，并确保内核与模块版本一致。

具体命令将在 M2 真机验证后提供。
