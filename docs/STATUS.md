# 状态

更新日期：2026-12-23。状态用语见 [AGENTS.md](../AGENTS.md#5-状态用语)。

**当前里程碑为 M2。本项目尚未在平板上运行过任何产物，以下没有真机结果。**

## 里程碑

| 里程碑 | 范围 | 状态 |
|---|---|---|
| M0 | 仓库骨架、文档、内核锁定、CI 检查 | `CI通过`（Repository checks [Run #1][checks-1]、[Run #3][checks-3]） |
| M1 | 用户空间包构建与 `[opd2413]` 软件源发布 | `CI通过`（[Run #1][repo-1]） |
| M1 | `linux-opd2413` 内核构建 | `开发中` |
| M1 | 本地固件打包 | `离线通过` |
| M2 | 基础根文件系统构建器、本地镜像组装工具、Windows 主机工具 | `离线通过` |
| M2 | 安装与首次启动 | `待验证` |
| 后续 | 硬件逐项验证、长期更新 | 规划中 |

[checks-1]: https://github.com/treant5612/onepluspad-2pro-omarchy/actions/runs/51308857280
[checks-3]: https://github.com/treant5612/onepluspad-2pro-omarchy/actions/runs/51315444978
[repo-1]: https://github.com/treant5612/onepluspad-2pro-omarchy/actions/runs/51314974338
[repo-2]: https://github.com/treant5612/onepluspad-2pro-omarchy/actions/runs/51315669907

## M2 明细

WSL2 使用 LF 检出目录。以下检查均退出 0，未构建完整系统镜像或刷写设备。

| 项目 | 状态 | 证据或说明 |
|---|---|---|
| 基础根文件系统构建器 `installer/rootfs/` | `离线通过` | `./tests/test-m2-rootfs.sh` 检查软件源、包列表、首次启动配置、固件过滤和工作流 |
| 本地镜像组装工具 `installer/assemble-images.sh` | `离线通过` | `./tests/test-m1.sh` 用合成数据验证预览和镜像输入，并检查预览与实际生成脚本均含 `-S autodetect`。未执行 chroot |
| Windows 主机工具 `installer/host-win/` | `离线通过` | `powershell -NoProfile -ExecutionPolicy Bypass -File .\tests\test-host-win.ps1` 验证主机预检、镜像校验和刷写保护，fastboot 调用均为模拟 |

## M1 明细

| 项目 | 状态 | 证据或说明 |
|---|---|---|
| `./tests/check-repo.sh`、`./tests/test-m1.sh` | `离线通过` | WSL2 下退出码均为 0。ShellCheck 与 62 项单元测试通过 |
| `linux-opd2413` | `开发中` | 内核构建见 [Build pacman repository Run #2][repo-2]。本表仅记录 PKGBUILD 语法、源码校验值、配置合并和合成 EFI stub 镜像的离线检查结果 |
| `opd2413-audio` | `CI通过` | [Build pacman repository Run #1][repo-1] 在 ARM64 上构建并校验。离线检查中拓扑与预期 SHA-256 一致 |
| `opd2413-device` | `CI通过` | [Run #1][repo-1] 在 ARM64 上构建并校验。`boot-switch` 的离线运行测试使用 x86 主机和空白计数文件 |
| `opd2413-omarchy` | `CI通过` | [Run #1][repo-1] 在 ARM64 上构建并校验。Lua 语法检查通过，未在 Hyprland 中加载 |
| `[opd2413]` 软件源发布 | `CI通过` | [Run #1][repo-1] 的 `publish` 作业成功发布上述用户空间包 |
| 软件包依赖 | `离线通过` | 名称在稳定源数据库中均存在，未实际安装 |
| 固件清单 | `离线通过` | 通过 schema 检查；97 个文件的大小与 SHA-256 已和实际文件核对 |
| `firmware/build-local-firmware-pkg.sh --rom-dir` | `离线通过` | 用真实固件文件构建，pacman 6.0.2 安装与 `-Qkk` 检查无差异。错误文件会中止构建 |
| 固件打包工具 `--adb` | `离线通过` | 仅用模拟的 `adb` 测试，确认只发出读取命令。未连接过平板 |
| `EXT4_IOC_CHECKPOINT` | `离线通过` | 用模拟的 ioctl 测试调用顺序与失败恢复，未在真实 ext4 上执行 |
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
| Btrfs 子卷布局 | `离线通过`（合成目录拆分与挂载配置检查） |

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
