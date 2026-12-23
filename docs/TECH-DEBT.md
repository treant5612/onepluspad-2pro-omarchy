# 技术债

编号不复用。解决后保留条目，并注明解决提交。

以下真机结果对应 2026-12-24 的 OPD2413（`04c3fb9`），步骤与结果见 [STATUS](STATUS.md)。

| 编号 | 问题 | 目标 | 状态 |
|---|---|---|---|
| TD-001 | 内核依赖第三方分支与 rc 基线 | 持续 | 未解决 |
| TD-002 | Wi-Fi 使用另一款设备的板级数据 | M2 | 来源已确定，待真机对比 |
| TD-003 | Btrfs 快照不包含 `/boot/erhai` | M2 | 自动快照 `真机通过`，回退同步 `待验证` |
| TD-004 | Omarchy 更新可能覆盖设备配置 | M2 | `NoExtract` 修复 `真机通过`，其余场景 `待验证` |
| TD-005 | `ufs-guard` 的保护有边界 | M2 | 分区权限 `真机通过`，整盘写入风险仍在 |
| TD-006 | UniXNU 启动发布链的兼容性 | M2 | A/B 升级与检查点 `真机通过`，兼容范围 `待验证` |
| TD-007 | 软件源可能未签名 | M2 | 未解决 |
| TD-008 | 内核从未在 CI 中编译 | M2 | 未解决 |
| TD-009 | 扬声器增益为保守的临时值 | M2 后 | 未解决 |

## TD-001 内核依赖第三方分支与 rc 基线

锁定提交来自 `yzddmr6/linux-sm8750`，基于 `v7.4-rc2`，包含尚未进入主线的驱动。上游停止维护或改写历史会影响更新与源码获取。

**处理**：按提交锁定，源码归档的校验值保存在 PKGBUILD；`upstream-watch.yml` 每周报告上游变化，不自动升级；基线正式发布后评估升级；跟踪各驱动的主线进度。

## TD-002 Wi-Fi 使用另一款设备的板级数据

上游使用 ROCKNIX 提供的 WCN7860 固件，其中的 `board-2.bin` 来自另一款设备。原厂板级数据已被上游打包为候选，但没有启用。板级数据影响射频性能与合规。

**现状**：默认由用户从 ROCKNIX 的锁定提交下载。`--stock-wifi-board` 改用原厂板级数据，输出与参考编码器逐字节一致，但未在设备上试过。

**处理**：在真机上对比两者后确定默认值。

## TD-003 Btrfs 快照不包含 `/boot/erhai`

内核与 initramfs 在 ext4 的 `linux_rootfs` 上，模块在 Btrfs 的 `@` 中。只回退 `@` 会造成内核与模块版本不一致，可能失去键盘、声音等模块化功能。

**现状**：内核、设备树与 initramfs 的副本都在 `@` 中，回退后运行 `opd2413-stage-boot` 即可重新发布。`opd2413-check-rollback-sync` 在 pacman 事务前后报告不一致。

**处理**：真机演练一次回退。目前启动时不检查一致性。

## TD-004 Omarchy 更新可能覆盖设备配置

- `omarchy refresh pacman` 会覆盖 `/etc/pacman.conf`，随后执行允许降级的升级。
- `NoExtract` 对已经解包的文件无效。
- Omarchy 的 Limine 与 Snapper 启动项工具面向 Limine，不适用于 UniXNU。

**现状**：`pacman-guard` 在 Omarchy 钩子中恢复规则，失败时终止刷新；ALPM 钩子在规则缺失时中止事务。

Omarchy 钩子通过 `/etc/skel` 安装，**在安装本包之前创建的用户须手动复制**。

**处理**：首次安装 Omarchy 前仍须写入 `NoExtract`。继续核对已有用户的钩子安装和 Limine 相关包的引入情况。

## TD-005 `ufs-guard` 的保护有边界

本项目的 `ufs-guard` 是独立编写的 MIT 代码，按本布局的 GPT 分区名放行。整盘设为只读会使所有分区只读，因此 `linux_*` 所在的整盘节点必须保持可写。root 仍可通过整盘节点改写其他分区或 GPT。

**真机核对**：仅 `linux_rootfs`、`linux_data` 和 `macos_nvram` 分区可写。此保护仅用于防止误操作。

## TD-006 UniXNU 启动发布链的兼容性

已完成（离线）：`opd2413-stage-boot` 实现检查、A/B 切换与检查点；PKGBUILD 的 `check()` 含与上游 `abl_display_handover` 等效的检查；`greetd` 声明了 `display-manager.service` 别名，由 Omarchy 启用。

**真机核对**：`opd2413-stage-boot` 从 `erhai.b` 切换到 `erhai.a`，完成 `EXT4_IOC_CHECKPOINT`，重启后进入新内核。

仍需核对以下两项。

- `Ext4Dxe.efi` 支持的 ext4 特性范围未确认，`mkfs.ext4` 的默认特性可能不兼容。
- 上游 initramfs 不含 AW88261 ACF 与 AudioReach 拓扑，本项目已列入，须核对加载时机与体积。

## TD-007 软件源可能未签名

没有配置 `REPO_GPG_KEY` 时，CI 发布未签名的包。客户端模板因此使用 `SigLevel = Optional`，只靠 HTTPS 与 GitHub 账户安全保护下载。

**处理**：正式发布前由维护者生成密钥并配置 `REPO_GPG_KEY`，分发公钥，将模板改为 `Required`。

## TD-008 内核从未在 CI 中编译

托管运行器的磁盘空间与 350 分钟时限是否够用尚不清楚。Arch Linux ARM 的 Rust、bindgen 与 pahole 版本也未与锁定内核一起验证过，可能影响 `ANDROID_BINDER_IPC_RUST`、`DEBUG_INFO_BTF` 与 `SCHED_CLASS_EXT`。

**处理**：先以 `publish=false` 单独构建 `linux-opd2413`。资源不足时关闭调试信息或改用自托管运行器。

## TD-009 扬声器增益为保守的临时值

没有原厂 DSP 保护，`opd2413-audio` 因此将上游的功放增益 350（−2.5 dB）降为 270（−22.5 dB），音量会明显偏低。

**处理**：增益 270/360（−22.5 dB）下播放音频 `真机通过`。更高增益的安全性仍需逐级验证。
