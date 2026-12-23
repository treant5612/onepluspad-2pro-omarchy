# 硬件

器件与驱动信息取自[锁定内核提交](../kernel/source.json)的 `sm8750-erhai.dts` 和配置片段，以及上游项目文档。**本项目的真机状态全部为 `待验证`。**

## 平台

| 项目 | 内容 |
|---|---|
| 型号 / 代号 | 一加平板 2 Pro，`OPD2413` / `erhai` |
| SoC | Qualcomm SM8750P |
| GPU | Adreno 830 |
| 内存 / 存储 | 16 GB / 512 GB UFS，4096 字节逻辑扇区 |
| 设备树 | `qcom/sm8750-erhai.dts`，`compatible = "oneplus,erhai", "qcom,sm8750"` |

## 器件与驱动

配置列取自锁定配置的合并结果：`y` 内建，`m` 模块，"—"表示不适用。

| 功能 | 器件 | 驱动 / 内核选项 | 配置 | 专用固件 |
|---|---|---|---|---|
| 存储 | UFS | `SCSI_UFS_QCOM` | y | 无 |
| 内置屏幕 | CSOT XN242，3392 × 2400，双 DSI / DSC | `DRM_MSM`、`DRM_PANEL_NOVATEK_NT36536` | y | 无 |
| 背光 | 2 × KTZ8868 | `BACKLIGHT_KTZ8866`、`BACKLIGHT_LED` | y | 无 |
| 触控 / 手写笔 | Novatek NT36536（SPI） | `TOUCHSCREEN_NT36536_SPI` | y | NT36536 |
| GPU | Adreno 830 | `DRM_MSM`；Mesa Freedreno / Turnip | y | zap、SQE、GMU、AQE |
| 音频 DSP | ADSP | `QCOM_Q6V5_PAS` | y | ADSP |
| 计算 DSP | CDSP | `QCOM_Q6V5_PAS` | y | CDSP |
| SoCCP | SoCCP | `QCOM_Q6V5_PAS` | y | SoCCP |
| 扬声器 | 6 × AW88261 | `SND_SOC_AW88261`、AudioReach | m | ACF、拓扑 |
| 麦克风 | WCD939x | `SND_SOC_WCD939X`、AudioReach | m | 拓扑 |
| Wi-Fi | WCN7860（PCIe） | `ATH12K` | y | WCN7860 |
| 蓝牙 | WCN7860（UART） | `BT_HCIUART_QCA` | y | rampatch、NVM |
| USB-C | DWC3、PMIC GLINK、UCSI | `USB_DWC3_QCOM`、`UCSI_PMIC_GLINK` | y | 依赖 ADSP |
| USB-C 模拟开关 | WCD939x | `TYPEC_MUX_WCD939X_USBSS` | y | 无 |
| 电池 | PMIC GLINK | `BATTERY_QCOM_BATTMGR` | y | 依赖 ADSP |
| 有线快充 | 2 × SC8547A | `CHARGER_SC8547A`、`CHARGER_ERHAI_PPS` | y | 无 |
| 笔充电 | CPS8601 | `CHARGER_CPS8601` | m | CPS8601 |
| 磁吸键盘 | Pogo 键盘与触控板 | `KEYBOARD_ONEPLUS_POGO` | m | 无 |
| 前置摄像头 | SC820CS | `VIDEO_SC820CS`、`VIDEO_QCOM_CAMSS` | m | 无 |
| 后置摄像头 | SC1300CS，CN3927 对焦马达 | `VIDEO_SC1300CS`、`VIDEO_CN3927` | m | 无 |
| 闪光灯 | PMIC flash | `LEDS_QCOM_FLASH` | m | 无 |
| 视频编解码 | Iris VPU 3.5 | `VIDEO_QCOM_IRIS` | m | `vpu35_4v` |
| 传感器 | SSC，运行于 ADSP | 用户态 `libssc`、`iio-sensor-proxy` | — | 依赖 ADSP |
| 实时时钟 | PMIC RTC | `RTC_DRV_PM8XXX` | y | 无 |
| 看门狗 | Gunyah | `GUNYAH_WATCHDOG` | y | 无 |
| 崩溃日志 | ramoops，1 MiB | `PSTORE_RAM` | y | 无 |

## 固件与 initramfs

内建驱动会在根文件系统挂载前请求固件。固件不在 initramfs 中时，探测可能失败，影响 GPU、触控、USB-C 与电池等功能。

| 固件 | 使用者 | 来源 | initramfs |
|---|---|---|---|
| Adreno 830 zap | GPU | 原厂 `vendor`，必须为原厂签名 | 必需 |
| Adreno 830 SQE、GMU、AQE | GPU | linux-firmware | 必需 |
| NT36536 | 触控 | 原厂 `dtbo` | 必需 |
| ADSP | 音频、USB-C、电池、传感器 | 原厂 `modem` | 必需 |
| CDSP | 计算 DSP | 原厂 `modem` | 必需 |
| SoCCP | 释放引导程序遗留的总线请求 | 原厂 `modem` | 必需 |
| AW88261 ACF | 扬声器 | 原厂 `odm` | 必需 |
| AudioReach 拓扑 | 音频 | 开源代码编译 | 必需 |
| WCN7860 Wi-Fi、蓝牙 | 无线 | ROCKNIX / 原厂 `bluetooth` | 驱动内建时必需，当前为内建 |
| Iris、CPS8601 | 视频、笔充电 | 原厂 `vendor`、`odm` | 否 |

具体路径与合规要求见[固件说明](../firmware/README.md)。

## 已知限制与风险

以下为**上游报告**，本项目尚未复核：

- **扬声器缺少原厂 DSP 保护。** 高音量可能损坏硬件，音频验证前须先限制增益；`opd2413-audio` 已将功放增益降低 20 dB（[TD-009](TECH-DEBT.md)）。
- Wi-Fi 处于关联状态时修改国家码，可能导致固件崩溃。
- 持续高负载下的温控不完整。
- USB-C 模拟耳机未实现；USB 设备模式在部分插拔后需要重启。
- 摄像头缺少镜头阴影校正。
