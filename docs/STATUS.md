# 状态

更新日期：2026-12-24。状态用语见 [AGENTS.md](../AGENTS.md#5-状态用语)。

**M2.5 三系统启动与首次启动 `真机通过`。M3 按功能记录结果，蓝牙和内置麦克风目前为 `真机启动`。**

本页真机记录均来自 **2026-12-24 的 OPD2413，提交 `04c3fb9`**。运行内核为 `7.4.0-rc2-2-opd2413`（`linux-opd2413 7.4rc2-2`），配套包为 `opd2413-device 1.0.0-3`、`opd2413-omarchy 1.0.0-3`、`opd2413-audio 1.0.0-1`。

## 里程碑

| 里程碑 | 范围 | 状态 |
|---|---|---|
| M0 | 仓库骨架、文档、内核锁定、CI 检查 | `CI通过`（Repository checks [Run #1][checks-1]、[Run #3][checks-3]） |
| M1 | 用户空间包构建与 `[opd2413]` 软件源发布 | `CI通过`（[Run #1][repo-1]） |
| M1 | `linux-opd2413` 内核包 | `真机通过`（升级与重启见 M3） |
| M1 | 本地固件打包 | `离线通过` |
| M2 | 基础根文件系统构建器、本地镜像组装工具、Windows 主机工具 | `离线通过` |
| M2.5 | 三系统安装、首次启动、在线扩容与 UFS 分区保护 | `真机通过` |
| M3 | 显示、GPU、背光、触控、键盘与触控板、电池供电时合盖、Wi-Fi、扬声器、电源管理 | `真机通过` |
| M3 | 蓝牙控制器、内置麦克风音源 | `真机启动` |
| M3 | 更新保护、Snapper 自动快照与 `/boot/erhai` A/B 升级 | `真机通过` |
| M4 | 传感器、手写笔、USB-C 外接 DP 显示、Waydroid | `规划中` |

[checks-1]: https://github.com/treant5612/onepluspad-2pro-omarchy/actions/runs/51308857280
[checks-3]: https://github.com/treant5612/onepluspad-2pro-omarchy/actions/runs/51315444978
[repo-1]: https://github.com/treant5612/onepluspad-2pro-omarchy/actions/runs/51314974338
[repo-2]: https://github.com/treant5612/onepluspad-2pro-omarchy/actions/runs/51315669907

## M2.5 三系统启动与首次启动

| 项目 | 状态 | 步骤与结果 |
|---|---|---|
| 三系统共存 | `真机通过` | 按 `android-linux-macos` 布局刷入 Android sparse 镜像，验证三系统启动。Android 64 GiB、`linux_rootfs` 60 GiB、`linux_data` 约 138 GiB、macOS 约 197 GiB |
| 首次启动 | `真机通过` | 核对在线扩容结果，Btrfs `linux_data` 从 16 GiB 扩至约 138 GiB，ext4 `linux_rootfs` 从 1 GiB 扩至 60 GiB。图形界面就绪后，`erhai-boot-healthy.service` 清零了 `macos_nvram` 中的启动计数 |
| `ufs-guard` | `真机通过` | 核对内部 UFS 各分区的只读标志。仅 `linux_rootfs`、`linux_data` 和 `macos_nvram` 为 `RO=0`，其中 `macos_nvram` 仅供 `boot-switch` 写启动计数。其余分区（包括 Android、macOS 和 OEM 分区）均为 `RO=1` |

## M3 硬件与桌面

真机验证发现，**`adsp.mdt` 必须与本机 `tz_a` 的 ColorOS 版本匹配**。打包时用 [`--modem-dir`](../firmware/README.md#优先使用本机-modem_a) 从本机配套的 `modem_a` 只读提取固件。以下电池管理、音频和霍尔盖开关结果均在 ADSP 上线后取得。

| 功能 | 状态 | 测试步骤与结果或脱敏启动记录 |
|---|---|---|
| 3.4K 显示、Adreno 830 与背光 | `真机通过` | 在 Hyprland 核对 `DSI-1 3392x2400@120Hz`、缩放 2 倍、硬件光标和 Mesa 26.3.1 的 `qcom,adreno-44050001`。背光调节正常，启用 120 Hz 动画后运行流畅 |
| NT36536 触屏 | `真机通过` | 加载 `nt36536-xn242.bin` 后测试点按和滚动，触点与显示位置对齐 |
| 官方磁吸 Pogo 键盘、触控板与霍尔盖开关 | `真机通过` | 键盘（`KA030_B_1.1.0_TP_A_10`）输入和触控板操作正常。`gpio97` 可检测合盖，电池供电时合盖正常熄屏并挂起 |
| 外接电源时合盖熄屏 | `待验证` | `opd2413-omarchy 1.0.0-3` 已部署关闭 `DSI-1` 的 DPMS 规则，仍需插电合盖复测 |
| WCN7860 Wi-Fi 7 | `真机通过` | 在 5 GHz、80 MHz 信道上测得 HE-MCS 11，最高协商速率 1200.9 Mbps。挂起恢复和重启后均能重新连接 |
| WCN7860 蓝牙 | `真机启动` | 重启后 udev 仍自动触发 `opd2413-bt-address@hci0` 设置本地管理地址。`hci0` 状态为 `Powered: yes`、`Pairable: yes` |
| 蓝牙音频 | `待验证` | 配对实际音频设备，测试断连时能否防止声音转到扬声器外放 |
| 6 个 AW88261 扬声器 | `真机通过` | `linux-opd2413 7.4rc2-2` 回移主线 `d00ba321499c`，修复 GCC 16 下的 `rtd->num_components` Oops。`OnePlus-Pad-2-Pro` 声卡注册成功，未出现 Oops。6 个 `aw88261` 功放均加载 `aw88261_acf.bin`，以保守增益 270/360（−22.5 dB）播放音频正常 |
| WCD939x 内置麦克风 | `真机启动` | PipeWire 已注册 `Internal microphones` 输入源 |
| 麦克风录音质量 | `待验证` | 仍需实际录音并回听 |
| 电池、充电与 `s2idle` | `真机通过` | 核对 `qcom_battmgr` 上报的电量和电压，读数准确。`PD_PPS` 快充实测约 33.9 W（3.997 V × 8.47 A）。进入 `s2idle` 后正常恢复 |

## M3 更新与恢复

| 项目 | 状态 | 步骤与结果 |
|---|---|---|
| 防滚动更新损坏与 Snapper | `真机通过` | 更新时 `pacman-guard` 检出并修复缺失的 `NoExtract` 规则，Snapper 在事务前后自动创建 pre/post 快照 |
| `/boot/erhai` A/B 升级 | `真机通过` | `mkinitcpio` 生成 initramfs，`opd2413-stage-boot` 从 `erhai.b`（`7.4.0-rc2-1-opd2413`）原子切换至 `erhai.a`（`7.4.0-rc2-2-opd2413`），完成 `EXT4_IOC_CHECKPOINT`。重启后从 `erhai.a` 正常进入新内核，`erhai-boot-healthy.service` 为 `active` |
| Snapper 回退与内核同步 | `待验证` | 快照不含 ext4 上的 `/boot/erhai`，仍需演练回退并核对内核与模块版本，见 [TD-003](TECH-DEBT.md#td-003-btrfs-快照不包含-booterhai) |

## M4 可选项目与其他硬件

传感器、手写笔、USB-C 外接 DP 显示和 Waydroid 为 `规划中`。其余 USB-C 功能、摄像头和视频硬件编解码为 `待验证`。器件与驱动见 [HARDWARE](HARDWARE.md)。

## M2 明细

以下为 M2 阶段的离线检查记录。WSL2 使用 LF 检出目录，各项检查均退出 0。安装与首次启动结果见上方 M2.5。

| 项目 | 状态 | 证据或说明 |
|---|---|---|
| 基础根文件系统构建器 `installer/rootfs/` | `离线通过` | `./tests/test-m2-rootfs.sh` 检查软件源、包列表、首次启动配置、固件过滤和工作流 |
| 本地镜像组装工具 `installer/assemble-images.sh` | `离线通过` | `./tests/test-m1.sh` 用合成数据验证预览和镜像输入，并检查预览与实际生成脚本均含 `-S autodetect`。未执行 chroot |
| Windows 主机工具 `installer/host-win/` | `离线通过` | `powershell -NoProfile -ExecutionPolicy Bypass -File .\tests\test-host-win.ps1` 验证主机预检、镜像校验和刷写保护，fastboot 调用均为模拟 |

## M1 明细

| 项目 | 状态 | 证据或说明 |
|---|---|---|
| `./tests/check-repo.sh`、`./tests/test-m1.sh` | `离线通过` | WSL2 下退出码均为 0。ShellCheck 与 62 项单元测试通过 |
| `linux-opd2413` 构建检查 | `离线通过` | 检查 PKGBUILD 语法、源码校验值、配置合并和合成 EFI stub 镜像。早期构建记录见 [Build pacman repository Run #2][repo-2]，`7.4rc2-2` 真机升级与重启结果见 M3 |
| `opd2413-audio` | `CI通过` | [Build pacman repository Run #1][repo-1] 在 ARM64 上构建并校验。离线检查中拓扑与预期 SHA-256 一致 |
| `opd2413-device` | `CI通过` | [Run #1][repo-1] 在 ARM64 上构建并校验。`boot-switch` 的离线运行测试使用 x86 主机和空白计数文件 |
| `opd2413-omarchy` | `CI通过` | [Run #1][repo-1] 在 ARM64 上构建并校验。该阶段离线检查覆盖 Lua 语法，Hyprland 实测见 M3 |
| `[opd2413]` 软件源发布 | `CI通过` | [Run #1][repo-1] 的 `publish` 作业成功发布上述用户空间包 |
| 软件包依赖 | `离线通过` | 名称在稳定源数据库中均存在，未实际安装 |
| 固件清单 | `离线通过` | 通过 schema 检查；97 个文件的大小与 SHA-256 已和实际文件核对 |
| `firmware/build-local-firmware-pkg.sh --rom-dir` | `离线通过` | 用真实固件文件构建，pacman 6.0.2 安装与 `-Qkk` 检查无差异。错误文件会中止构建 |
| 固件打包工具 `--adb` | `离线通过` | 仅用模拟的 `adb` 测试，确认只发出读取命令。未连接过平板 |
| `EXT4_IOC_CHECKPOINT` 调用顺序与失败恢复 | `离线通过` | 使用模拟 ioctl 测试。真实 ext4 上的正常升级路径见 M3 |
| `upstream-watch.yml` | `离线通过` | actionlint 1.7.7 通过 |

## M0 明细

| 项目 | 状态 | 证据或说明 |
|---|---|---|
| 仓库检查 `tests/check-repo.sh` | `CI通过` | Repository checks [Run #1][checks-1]（`f8e518c`）、[Run #3][checks-3]（`b875342`） |
| 内核锁定 | `离线通过` | 锁定提交可获取，Makefile 版本为 7.4.0-rc2，设备树与六个上游片段均存在 |
| `opd2413-arch.config` | `离线通过` | 用锁定提交的 `merge_config.sh` 合并，片段中的选项全部保留。使用 x86 主机编译器，未编译内核 |
| 固件清单 schema | `离线通过` | 通过 draft-07 元模式检查，并用正反示例验证 |
| Omarchy 稳定源 | `离线通过` | 数据库可下载，版本见 [ARCHITECTURE](ARCHITECTURE.md#软件来源)。未安装 |

配置合并环境没有 Rust 与 pahole，因此上游的 `ANDROID_BINDER_IPC_RUST`、`DEBUG_INFO_BTF` 和 `SCHED_CLASS_EXT` 未生效。须在 CI 的 ARM64 环境中重新验证；缺失时 PKGBUILD 会给出警告。

## 其他离线检查

| 组件 | 状态 |
|---|---|
| 固件提取工具 | `离线通过` |
| initramfs 固件钩子 | `离线通过`（模拟 mkinitcpio 函数） |
| Snapper 回退一致性检查 | `离线通过`（真机回退见 M3 待验证项） |
| Btrfs 子卷布局 | `离线通过`（合成目录拆分与挂载配置检查） |
