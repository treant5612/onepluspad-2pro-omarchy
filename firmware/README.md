<!-- # SPDX-License-Identifier: MIT -->
# 固件

本仓库**不含任何固件二进制**，只保存说明与清单格式。固件由用户在本机提取，只在本机使用。

## 合规规则

1. 不提交固件：包括 `.mbn`、`.fw`、`.bin`、`.elf`、`.img`，以及高通分段镜像 `.mdt` / `.bNN`。改名、压缩或编码后同样不允许。
2. 不发布含专有固件的软件包、initramfs 或磁盘镜像，GitHub Release 也不例外。
3. 不提交设备唯一数据：序列号、Wi-Fi / 蓝牙地址、传感器与射频校准数据、`persist` 内容。
4. 清单只记录来源、路径、大小与 SHA-256。

`.gitignore` 与 `tests/check-repo.sh` 检查文件类型，但不能替代人工审查。

## 所需固件

路径相对于 `/usr/lib/firmware`，取自锁定内核的设备树与上游固件说明。"initramfs" 列为本项目的 UniXNU 启动契约要求。

| 类别 | 路径 | 来源 | initramfs |
|---|---|---|---|
| GPU zap | `qcom/sm8750/erhai/gen80000_zap.mbn` | 原厂 `vendor` | 必需 |
| GPU SQE / GMU / AQE | `qcom/gen80000_sqe.fw`、`gen80000_gmu.bin`、`gen80000_aqe.fw` | linux-firmware | 必需 |
| 触控 | `novatek/nt36536-xn242.bin` | 原厂 `dtbo`（嵌在 overlay 属性中） | 必需 |
| ADSP | `qcom/sm8750/erhai/adsp.*`、`adsp_dtb.*` | 原厂 `modem` | 必需 |
| DSP 服务描述 | `qcom/sm8750/erhai/` 下的 `adspr.jsn`、`adsps.jsn`、`adspua.jsn`、`battmgr.jsn`、`cdspr.jsn` | 本机 `modem_a` | 使用 `--modem-dir` 时加入 |
| CDSP | `qcom/sm8750/erhai/cdsp.*`、`cdsp_dtb.*` | 原厂 `modem` | 必需 |
| SoCCP | `qcom/sm8750/erhai/soccp.mbn` | 原厂 `modem` | 必需 |
| 功放配置 | `awinic/erhai/aw88261_acf.bin` | 原厂 `odm` | 必需 |
| 音频拓扑 | AudioReach topology | 由开源代码编译 | 必需 |
| Wi-Fi | `ath12k/WCN7860/hw2.0/` | 见下文 | 驱动内建时必需 |
| 蓝牙 | `qca/gngbtfw20.mbn`、`gngbtnv20.bin` | 原厂 `bluetooth` | 驱动内建时必需 |
| 视频编解码 | `qcom/sm8750/erhai/vpu35_4v.mbn` | 原厂 `vendor` | 否 |
| 笔充电 | `wireless_pen/24926/cps8601_firmware.bin` | 原厂 `odm` | 否 |

- 锁定的上游配置中 `ath12k` 与蓝牙均为内建（`=y`），因此目前 Wi-Fi 和蓝牙固件也须进入 initramfs。
- zap 必须使用原厂签名的版本。据上游说明，linux-firmware 中的 SM8750 zap 使用高通测试根签名，会被本机 TZ 拒绝。
- Wi-Fi 固件默认来自 ROCKNIX，其板级数据属于另一款设备（[TD-002](../docs/TECH-DEBT.md)）。
- 默认列表见 [`manifest.json`](manifest.json)。包内清单中 `initramfs` 为真的文件会写入 `early-firmware.list`，任何一个缺失都会中止 initramfs 生成。

## 优先使用本机 modem_a

不同 ColorOS 版本的 ADSP 固件可能被本机 `tz_a` 拒绝，日志会出现 `error -22 setting up firmware qcom/sm8750/erhai/adsp.mdt`。ADSP 离线会影响电池管理（`qcom_battmgr`）、音频和霍尔盖传感器供电，可能导致 `gpio97` 持续为低电平、约每 27 秒循环挂起。请使用这台平板与当前系统配套的固件，不要写入或替换 `modem_a` 或 `tz_a`。

将 `--modem-dir` 指向**只读挂载的本机 `modem_a` 根目录**或从该分区提取的 **`image/` 目录**。工具只读目录，不挂载或写入分区。其余文件仍须另行提供，例如：

```sh
./firmware/build-local-firmware-pkg.sh --modem-dir /mnt/modem_a --fetch-upstream
./firmware/build-local-firmware-pkg.sh --modem-dir /path/to/modem_a/image \
  --rom-dir /path/to/rom --fetch-rocknix
```

工具在一个目录中查找 `adsp`、`adsp_dtb`、`cdsp`、`cdsp_dtb` 四组 `.mdt` 和 `.bNN`，按 ELF32 程序头的索引和文件大小校验分段。只有内存占用、没有文件内容的段无需文件，因此某个版本可能有 `adsp.b24` 而没有 `adsp.b25`。还需 `soccp.mbn` 和 `battmgr.jsn`。上表中其余四个服务描述文件按实际存在情况收录。必需文件缺失或分段大小不符时中止，不从其他来源拼凑。

这些文件安装到 `/usr/lib/firmware/qcom/sm8750/erhai/`。包内 `/usr/share/opd2413/firmware-manifest.json` 记录本地大小和 SHA-256，`early-firmware.list` 使用实际文件名。组装镜像时会重新校验分段和清单。**本地哈希只能检查内容一致性，不能证明来源或版本匹配。** 请仅使用可信的本机提取物和自己生成的包。更换固件后须重新生成 initramfs。

## 本地生成固件包

在任意 Linux 电脑或 WSL2 上运行：

```sh
# 已解包的官方 ROM：modem、vendor、odm、dtbo、bluetooth 的 .img 或目录
./firmware/build-local-firmware-pkg.sh --rom-dir /path/to/rom --fetch-rocknix

# 或读取运行 ColorOS 且已 root 的平板
./firmware/build-local-firmware-pkg.sh --adb --fetch-rocknix

# 先离线检查多个本地目录，再按需联网补齐缺项
./firmware/build-local-firmware-pkg.sh --extra-dir vendor/erhai --extra-dir other --check-coverage
./firmware/build-local-firmware-pkg.sh --extra-dir vendor/erhai --fetch-upstream
```

- 默认锁定 ROM `OPD2413_11.C.34_1340_202607031844`。除显式指定的本机 modem 文件外，所有输入仍须符合 [`manifest.json`](manifest.json) 的大小和 SHA-256。
- `--adb` 只执行 `getprop`、`id` 与 `cat`，不写平板。此方式尚未在真机上试过。
- `--fetch-rocknix` 从锁定提交下载 Wi-Fi 固件，也可用 `--rocknix-dir` 指定本地副本。
- `--extra-dir` 可重复，递归查找安装名或原始文件名。即使同名，也只接受大小和 SHA-256 均匹配的文件。
- `--fetch-upstream` 仅按需从 `yzddmr6/onepluspad-2pro-mainline` 的 `c0285888fde6e0a6e980d8f86f8dc9eef89f9d1a` 下载缺少的厂商文件，校验后存入 `cache/upstream-firmware/`。用 `--upstream-dir` 指定本地仓库或其 `packaging/firmware/` 目录可替代该下载。
- `--check-coverage` 报告找到的数量和缺项，不生成包。缺项本身不影响报告退出码。默认离线，显式添加下载选项才联网。报告包含发行版提供的 `linux-firmware-qcom` 文件，打包时这些文件仍由基础系统提供。
- `--stock-wifi-board` 改用原厂 Wi-Fi 板级数据，未经设备验证。
- 需要 `python3`、`zstd`、`erofs-utils`、`mtools`；`--adb` 另需 `adb`。其他选项见 `--help`。

结果为 `out/opd2413-firmware-*.pkg.tar.zst`，可用 `pacman -U` 安装或交给 `installer/assemble-images.sh`。下载缓存和产物仅保存在 Git 忽略的 `cache/` 和 `out/` 中，临时目录位于 `work/`。**固件、软件包、initramfs 和含固件的镜像只供本机使用，严禁提交、分享或上传。**

## 离线组装镜像

只使用可信的 CI 基础系统。先在 Linux 或 WSL2 上预检，工作目录应位于支持 Linux 权限和符号链接的文件系统上。

```sh
./installer/assemble-images.sh --base-rootfs out/base.tar.zst \
  --firmware-pkg out/opd2413-firmware-*.pkg.tar.zst --work ~/work --dry-run
```

复用旧基础系统时，可重复指定 `--extra-pkg 路径`，例如 `--extra-pkg out/opd2413-device-1.0.0-2-aarch64.pkg.tar.zst --extra-pkg out/opd2413-omarchy-1.0.0-2-any.pkg.tar.zst`。只使用可信的包。预检和正式组装都会在验证固件、生成 initramfs 前按参数顺序覆盖文件，不运行安装脚本，也不更新 pacman 数据库。若旧系统的 `/etc/pacman.conf` 缺少新规则，首次升级前请在平板上运行 `sudo /usr/lib/opd2413/pacman-guard`。

预检需要 GNU tar、zstd 和 Python 3。正式组装时去掉 `--dry-run`，以 root 运行以保留文件属主，并安装 e2fsprogs 和支持 `--subvol` 的 btrfs-progs。默认在 chroot 中运行 mkinitcpio，跨架构时需注册静态 QEMU 的 AArch64 binfmt 处理器，也可用 `--initrd` 指定已包含早期固件的镜像。结果为 `out/images/` 中的两个镜像和 `SHA256SUMS`。
