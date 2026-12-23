# Arch Linux ARM + Omarchy for OnePlus Pad 2 Pro

> **English overview.** This project ports Arch Linux ARM with Omarchy 4.x (Hyprland) to run natively on the OnePlus Pad 2 Pro (`OPD2413` / `erhai` / SM8750P), and aims to keep it working through rolling updates. It shares the UniXNU multi-OS partition layout with ColorOS and macOS. The repository contains no firmware binaries.
>
> **Status: M1, packaging and tooling checked offline only. The kernel has not been compiled, CI has not run, there is nothing to install yet, and nothing has been verified on hardware.** See [docs/STATUS.md](docs/STATUS.md).

在一加平板 2 Pro 上原生运行 Arch Linux ARM 与 Omarchy 4.x（Hyprland），并能长期跟随滚动更新。

**当前处于 M1：软件包、固件打包工具与 CI 已编写并通过离线检查。内核尚未编译，CI 尚未运行，没有可安装的产物，也没有任何真机验证结果。** 进度见 [STATUS](docs/STATUS.md)。

## 目标设备

| 项目 | 规格 |
|---|---|
| 型号 / 代号 | 一加平板 2 Pro，`OPD2413` / `erhai` |
| SoC / GPU | SM8750P / Adreno 830 |
| 内存与存储 | 16 GB + 512 GB |

其他型号、存储容量和分区布局不在支持范围内。

## 设计要点

- **多系统共存**：兼容 [onepluspad-2pro-macos](https://github.com/yzddmr6/onepluspad-2pro-macos) 的 `android-linux-macos` 512 GB 布局，由 UniXNU 菜单选择 ColorOS、Linux 或 macOS。
- **防滚动更新损坏**：使用 Omarchy 的稳定镜像，设备包放在优先级最高的 `[opd2413]` 源，内核按提交锁定，根文件系统用 Btrfs 快照回退。
- **原子更新内核**：`/boot/erhai` 以 A/B 目录切换，写完后强制 ext4 检查点，确保 UEFI 读到新文件。
- **零固件二进制**：仓库不含专有固件，由用户在本机提取，见[固件说明](firmware/README.md)。
- **保护其他系统**：Linux 下默认将 Android 与 macOS 分区设为只读。

以上是设计目标，实现进度以 [STATUS](docs/STATUS.md) 为准。

## 仓库结构

| 路径 | 内容 |
|---|---|
| [`kernel/`](kernel/) | 内核提交锁定与 Arch 配置片段 |
| [`packages/`](packages/) | `[opd2413]` 源的 PKGBUILD 与配置 |
| [`firmware/`](firmware/) | 固件规则、清单与本地打包工具，不含固件 |
| [`tools/repo/`](tools/repo/) | CI 使用的构建、检查与发布脚本 |
| [`docs/`](docs/) | 文档 |
| [`tests/check-repo.sh`](tests/check-repo.sh) | 合规、元数据与语法检查，CI 运行同一脚本 |
| [`tests/test-m1.sh`](tests/test-m1.sh) | 软件包与设备脚本测试 |
| [`AGENTS.md`](AGENTS.md) | 工程与 AI 维护规范 |

## 文档

| 想了解 | 阅读 |
|---|---|
| 分区、启动链与更新策略 | [ARCHITECTURE](docs/ARCHITECTURE.md) |
| 当前进度 | [STATUS](docs/STATUS.md) |
| 硬件、驱动与固件 | [HARDWARE](docs/HARDWARE.md) |
| 安装前提与计划流程 | [INSTALL](docs/INSTALL.md) |
| 已知技术债 | [TECH-DEBT](docs/TECH-DEBT.md) |

## 参与贡献

先阅读 [AGENTS.md](AGENTS.md)，提交前运行：

```sh
./tests/check-repo.sh
./tests/test-m1.sh
```

不要在 Issue、日志或提交中附带固件、序列号、网络地址或校准数据。

## 许可证与致谢

本仓库原创内容采用 [MIT](LICENSE) 许可证，第三方项目保留各自的许可证，详见 [NOTICE](NOTICE)。

感谢 [yzddmr6](https://github.com/yzddmr6) 的 SM8750 内核、Linux 与 macOS 移植，[fedora-opd2413](https://github.com/oodzchen/fedora-opd2413)、[Omarchy](https://github.com/omacom/omarchy)、[omarchy-arm-utm](https://github.com/ggalancs/omarchy-arm-utm)、[Fydetab Duo imagebuild](https://github.com/Linux-for-Fydetab-Duo/imagebuild)、[ROCKNIX](https://github.com/ROCKNIX/distribution)、Arch Linux ARM，以及 Linux、Mesa 和 AudioReach 社区。

本项目与一加、高通、Apple、Omarchy 及 Arch Linux ARM 官方无关。
