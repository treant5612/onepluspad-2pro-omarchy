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
- 完整列表见 [`manifest.json`](manifest.json)；其中 `initramfs` 为真的文件会写入 `early-firmware.list`，任何一个缺失都会中止 initramfs 生成。

## 本地生成固件包

在任意 Linux 电脑或 WSL2 上运行：

```sh
# 已解包的官方 ROM：modem、vendor、odm、dtbo、bluetooth 的 .img 或目录
./firmware/build-local-firmware-pkg.sh --rom-dir /path/to/rom --fetch-rocknix

# 或读取运行 ColorOS 且已 root 的平板
./firmware/build-local-firmware-pkg.sh --adb --fetch-rocknix
```

- 支持的 ROM 版本为 `OPD2413_11.C.34_1340_202607031844`。每个文件都必须与 [`manifest.json`](manifest.json) 的大小和 SHA-256 一致，否则中止。
- `--adb` 只执行 `getprop`、`id` 与 `cat`，不写平板。此方式尚未在真机上试过。
- `--fetch-rocknix` 从锁定提交下载 Wi-Fi 固件，也可用 `--rocknix-dir` 指定本地副本。
- `--stock-wifi-board` 改用原厂 Wi-Fi 板级数据，未经设备验证。
- 需要 `python3`、`zstd`、`erofs-utils`、`mtools`；`--adb` 另需 `adb`。其他选项见 `--help`。

结果为 `out/opd2413-firmware-*.pkg.tar.zst`，在平板上用 `pacman -U` 安装。它含专有固件，**只供本机使用，不得分享或上传**。`work/` 与 `out/` 已被 Git 忽略。
