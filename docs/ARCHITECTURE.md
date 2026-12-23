# 架构

本文描述目标设计。实现进度见 [STATUS](STATUS.md)，强制规则见 [AGENTS.md](../AGENTS.md)。

## 分区布局

采用 `onepluspad-2pro-macos` 的 `android-linux-macos` 512 GB 布局：

| 分区 | 大小 | 文件系统 | 用途 | Linux 下 |
|---|---|---|---|---|
| `userdata` | 16 GiB | Android | ColorOS 数据 | 只读 |
| `linux_rootfs` | 60 GiB | **ext4** | UniXNU 读取的 `/boot/erhai` | 可写 |
| `linux_data` | 约 162 GiB | **Btrfs**，`compress=zstd:1` | Arch 根与用户数据 | 可写 |
| `macos_esp` | 1 GiB | FAT32 | `EFI/UniXNU/unixnu.toml`、`Ext4Dxe.efi`、DarwinLoader | 默认只读 |
| `macos_nvram` | 8 MiB | 原始记录 | 启动尝试计数 | 仅 `boot-switch` 写入 |
| `macos` | 约 221 GiB | APFS | macOS | 只读 |

`linux_rootfs` 沿用上游分区名，但在本项目中**不是** Arch 的根分区。它必须是 ext4，因为 UniXNU 只能通过 `Ext4Dxe.efi` 读取 Linux 启动文件。

`linux_data` 的子卷：

| 子卷 | 挂载点 | 用途 |
|---|---|---|
| `@` | `/` | 系统，Snapper 快照对象 |
| `@home` | `/home` | 用户数据 |
| `@log` | `/var/log` | 回退后保留日志 |
| `@pkg` | `/var/cache/pacman/pkg` | 包缓存，不进入快照 |
| `@snapshots` | `/.snapshots` | Snapper 快照 |

## 启动链

```text
原厂 ABL
  └─ boot_a：Stage 0 与板级 UEFI（由 macOS 项目安装）
       └─ macos_esp：UniXNU.efi，读取 unixnu.toml
            ├─ ColorOS
            ├─ macOS：DarwinLoader
            └─ Linux：Ext4Dxe.efi 读取 linux_rootfs:/boot/erhai/
                 └─ 内核 EFI stub → initramfs → linux_data 的 @ 子卷
                      └─ 图形界面 → erhai-boot-healthy → 清零启动计数
```

本项目从 `/boot/erhai/` 开始负责，不修改 `boot_a`、UEFI 或 UniXNU。

## 内核发布

```text
/boot/
├── erhai -> erhai.a      当前版本
├── erhai.a/              vmlinuz  initrd.img  dtb  cmdline
└── erhai.b/              上一版本，也是下次写入目标
```

写入非活动目录后，原子切换符号链接，再调用 `EXT4_IOC_CHECKPOINT`。检查点将日志中的元数据写回文件系统主体，因为 `Ext4Dxe.efi` 只读且不重放日志。文件要求与步骤见 [AGENTS.md](../AGENTS.md#2-unixnu-启动契约)。

A/B 目录保证更新中断时仍有完整的旧版本。它本身不会自动回退：新内核无法启动时，仍需把链接切回旧目录。

`linux_rootfs` 在 Arch 中挂载于 `/boot/erhai-vol`，因此上图的 `/boot/` 在系统中是 `/boot/erhai-vol/boot/`。挂载项由 M2 写入 `fstab`。

发布由 `opd2413-stage-boot` 完成，内核或 initramfs 更新后由 ALPM 钩子调用：

1. 从已安装的模块目录、mkinitcpio 输出和 `/etc/opd2413/cmdline` 收集四个文件，检查 EFI stub、设备树、命令行，以及内核、模块、initramfs 的版本是否一致。
2. 试运行检查点，不可用则在改动前退出。
3. 写入非活动目录并 `fsync`，执行检查点；若该目录原有内容，擦除前先执行一次检查点。
4. 原子切换链接并更新 `erhai.meta.json`（各目录的内核版本与 SHA-256），再次执行检查点。

任一步失败都恢复原链接与元数据，并返回非零值。内容未变时不写入，以保留另一目录中的旧版本。

| 选项 | 用途 |
|---|---|
| `--status` | 检查两个目录 |
| `--rollback` | 校验后切回另一目录 |
| `--offline` | 跳过检查点，仅用于制作镜像 |

## 软件来源

| 顺序 | 源 | 内容 |
|---|---|---|
| 1 | `[opd2413]` | 设备内核、启动发布工具、设备配置、保护规则 |
| 2 | `[omarchy]` | `https://pkgs.omarchy.org/stable/$arch` |
| 3 | `[core]` `[extra]` `[alarm]` | `https://arm-stable-mirror.omarchy.org/$arch/$repo` |

2026-12-23 查询稳定源的软件包数据库，得到以下版本：

| 包 | 版本 | 源 |
|---|---|---|
| `omarchy` | 4.6.2-1 | `[omarchy]` |
| `hyprland` | 0.57.2-12.1 | `[omarchy]` |
| `mesa`、`vulkan-freedreno` | 1:26.3.1-3 | `[extra]` |
| `linux-firmware-qcom` | 20261124-1 | `[core]` |

该版本的 Mesa 通过 Freedreno 与 Turnip 支持 Adreno 830，因此计划直接使用发行版 Mesa，不维护分支。

`[opd2413]` 不会分发专有固件，固件包由用户在本机生成。

`[opd2413]` 托管在 GitHub Release `repo` 中，由 [`build-repo.yml`](../.github/workflows/build-repo.yml) 在原生 ARM64 运行器上构建：

- 手动触发，可选全部、用户态或单个包；推送 `pkg-*` 标签则构建全部。
- 发布前检查元数据、许可证与启动契约，发现固件即失败。
- 未重新构建的包保留；已发布的同版本文件不会被覆盖。
- 配置 `REPO_GPG_KEY` 后签名，否则不签名（[TD-007](TECH-DEBT.md)）。

[`upstream-watch.yml`](../.github/workflows/upstream-watch.yml) 每周检查上游并更新 Issue，不改代码。

## 更新保护

| 风险 | 措施 |
|---|---|
| 滚动更新引入不兼容版本 | 使用 Omarchy 稳定镜像 |
| 通用内核替换设备内核 | `[opd2413]` 优先，`IgnorePkg` 屏蔽通用内核 |
| Omarchy 的 mkinitcpio 配置改变 initramfs | `NoExtract` 排除 `00-omarchy-hooks.conf`、`omarchy_hooks.conf` 和 `thunderbolt_module.conf`；`50-opd2413.conf` 显式设置平板的 `HOOKS` |
| `omarchy refresh pacman` 覆盖 `/etc/pacman.conf` | `pre-refresh-pacman` 钩子在升级事务前恢复规则 |
| 升级后系统异常 | 升级前创建 Btrfs / Snapper 快照 |
| 内核文件写入中断或读到旧内容 | A/B 目录与 ext4 检查点 |

`omarchy refresh pacman` 的执行顺序是：备份并覆盖 `pacman.conf`，运行 `pre-refresh-pacman` 钩子，再执行 `-Syyuu`。`-uu` 允许降级，因此规则必须在钩子阶段恢复，事后修复已经太晚。

## 内核配置

`kernel/source.json` 锁定源码提交与合并顺序：arm64 `defconfig` → 上游片段 → [`opd2413-arch.config`](../kernel/config/opd2413-arch.config)。硬件支持留在上游片段，本项目片段只包含发行版与启动契约所需的选项。

上游构建还使用 `sm8750-snap.config`，它为 snapd 启用 AppArmor。本项目不使用 Snap，因此不合并。
