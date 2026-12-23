# 状态

更新日期：2026-12-23。状态用语见 [AGENTS.md](../AGENTS.md#5-状态用语)。

**当前里程碑：M1。本项目尚未在平板上运行过任何产物，以下没有真机结果。**

## 里程碑

| 里程碑 | 范围 | 状态 |
|---|---|---|
| M0 | 仓库骨架、文档、内核锁定、CI 检查 | `离线通过` |
| M1 | 固件本地提取与清单、内核与设备包、ARM64 软件源 CI | `离线通过`（内核未编译，见下） |
| M2 | 根文件系统、`/boot/erhai` 发布、安装流程、首次启动 | 规划中 |
| 后续 | 硬件逐项验证、长期更新 | 规划中 |

## M1 明细

开发机为 x86_64 Ubuntu 24.04。以下均未在 ARM64、Arch Linux ARM 或平板上运行。

| 项目 | 状态 | 证据或说明 |
|---|---|---|
| `tests/check-repo.sh`、`tests/test-m1.sh` | `离线通过` | 退出码均为 0。`test-m1.sh` 含 shellcheck 与 47 项单元测试，只用合成数据 |
| `linux-opd2413` | `开发中` | **内核从未编译。** 仅验证：PKGBUILD 语法、源码校验值、配置合并后必需选项全部保留、EFI stub 检查函数能接受与拒绝合成镜像 |
| `opd2413-audio` | `离线通过` | makepkg 6.0.2 构建成功，拓扑与预期 SHA-256 一致 |
| `opd2413-device` | `离线通过` | makepkg 构建成功；`boot-switch` 只用 x86 编译器编译，并在空白计数文件上运行通过 |
| `opd2413-omarchy` | `离线通过` | makepkg 构建成功，Lua 语法检查通过，未在 Hyprland 中加载 |
| 软件包依赖 | `离线通过` | 名称在稳定源数据库中均存在，未实际安装 |
| 固件清单 | `离线通过` | 通过 schema 检查；97 个文件的大小与 SHA-256 已和实际文件核对 |
| 固件打包工具 `--rom-dir` | `离线通过` | 用真实固件文件构建，pacman 6.0.2 安装与 `-Qkk` 检查无差异；错误文件会中止构建 |
| 固件打包工具 `--adb` | `离线通过` | 仅用模拟的 `adb` 测试，确认只发出读取命令。未连接过平板 |
| `EXT4_IOC_CHECKPOINT` | `离线通过` | 用模拟的 ioctl 测试调用顺序与失败恢复，未在真实 ext4 上执行 |
| `build-repo.yml`、`upstream-watch.yml` | `离线通过` | actionlint 1.7.7 通过；发布脚本用模拟的 `gh` 测试。**未在 GitHub 上运行** |

## M0 明细

| 项目 | 状态 | 证据或说明 |
|---|---|---|
| 仓库检查 `tests/check-repo.sh` | `离线通过` | 本地退出码为 0 |
| GitHub Actions | 待验证 | 仓库尚未推送，工作流没有运行过 |
| 内核锁定 | `离线通过` | 锁定提交可获取，Makefile 版本为 7.4.0-rc2，设备树与六个上游片段均存在 |
| `opd2413-arch.config` | `离线通过` | 用锁定提交的 `merge_config.sh` 合并，片段中的选项全部保留。使用 x86 主机编译器，未编译内核 |
| 固件清单 schema | `离线通过` | 通过 draft-07 元模式检查，并用正反示例验证 |
| Omarchy 稳定源 | `离线通过` | 数据库可下载，版本见 [ARCHITECTURE](ARCHITECTURE.md#软件来源)。未安装 |

配置合并环境没有 Rust 与 pahole，因此上游的 `ANDROID_BINDER_IPC_RUST`、`DEBUG_INFO_BTF` 和 `SCHED_CLASS_EXT` 未生效。须在 CI 的 ARM64 环境中重新验证；缺失时 PKGBUILD 会给出警告。

## 软件组件

| 组件 | 状态 |
|---|---|
| 固件提取工具 | `离线通过` |
| 内核包 | `开发中` |
| initramfs 固件钩子 | `离线通过`（模拟 mkinitcpio 函数，未生成过真实镜像） |
| `/boot/erhai` 发布工具 `opd2413-stage-boot` | `离线通过` |
| `ufs-guard`（适配本布局） | `离线通过`（模拟 sysfs） |
| `erhai-boot-healthy.service` 与 `boot-switch` 打包 | `离线通过` |
| `pacman.conf` 保护钩子 | `离线通过` |
| Snapper 模板与回退检查 | `离线通过`（模板未在 Snapper 中加载） |
| Btrfs 子卷 | 规划中 |

## 硬件

全部为 `待验证`，器件与驱动见 [HARDWARE](HARDWARE.md)。上游项目报告的支持情况不代表本项目的结果。

| 功能 | 状态 |
|---|---|
| 启动与 UFS | 待验证 |
| 显示、背光、触控 | 待验证 |
| GPU 加速与 Hyprland | 待验证 |
| Wi-Fi、蓝牙 | 待验证 |
| 扬声器、麦克风 | 待验证 |
| USB-C、外接显示 | 待验证 |
| 电池、充电 | 待验证 |
| 磁吸键盘、手写笔 | 待验证 |
| 摄像头、传感器 | 待验证 |
| 视频硬件编解码 | 待验证 |
| 挂起与恢复 | 待验证 |
| 与 ColorOS、macOS 共存 | 待验证 |
