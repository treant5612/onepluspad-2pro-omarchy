# 技术债

编号不复用。解决后保留条目，并注明解决提交。

| 编号 | 问题 | 目标 | 状态 |
|---|---|---|---|
| TD-001 | 内核依赖第三方分支与 rc 基线 | 持续 | 未解决 |
| TD-002 | Wi-Fi 固件来源与板级数据未确定 | M1 | 未解决 |
| TD-003 | Btrfs 快照不包含 `/boot/erhai` | M2 | 未解决 |
| TD-004 | Omarchy 更新可能覆盖设备配置 | M2 | 未解决 |
| TD-005 | `ufs-guard` 需适配本布局，且保护有边界 | M2 | 未解决 |
| TD-006 | UniXNU 启动发布链未实现、未验证 | M2 | 未解决 |

## TD-001 内核依赖第三方分支与 rc 基线

锁定提交来自 `yzddmr6/linux-sm8750`，基于 `v7.4-rc2`，包含尚未进入主线的驱动。上游停止维护或改写历史会影响更新与源码获取。

**处理**：按提交锁定；M1 保存源码归档的校验值；基线正式发布后评估升级；跟踪各驱动的主线进度。

## TD-002 Wi-Fi 固件来源与板级数据未确定

上游使用 ROCKNIX 提供的 WCN7860 固件，其中的 `board-2.bin` 来自另一款设备。原厂板级数据已被上游打包为候选，但没有启用。板级数据影响射频性能与合规。

**处理**：M1 确定可由用户本地获取的来源；M2 之后在真机上对比。

## TD-003 Btrfs 快照不包含 `/boot/erhai`

内核与 initramfs 在 ext4 的 `linux_rootfs` 上，模块在 Btrfs 的 `@` 中。只回退 `@` 会造成内核与模块版本不一致，可能失去键盘、声音等模块化功能。

**处理**：把启动文件的副本随内核包保存在 `@` 中，回退后重新发布；发布与启动时检查版本一致。

## TD-004 Omarchy 更新可能覆盖设备配置

- `omarchy refresh pacman` 会覆盖 `/etc/pacman.conf`，随后执行允许降级的升级。
- `NoExtract` 对已经解包的文件无效。
- Omarchy 的 Limine 与 Snapper 启动项工具面向 Limine，不适用于 UniXNU。

**处理**：安装 `pre-refresh-pacman` 钩子，并添加 pacman 事务前检查，规则缺失时中止；安装 Omarchy 前写入 `NoExtract`；确认 Limine 相关包不会被带入。

## TD-005 `ufs-guard` 需适配本布局，且保护有边界

现有实现来自 `fedora-opd2413`，按 `ARMADA*` 分区名放行，需要改为本布局的名称，并允许 `boot-switch` 写 `macos_nvram`。整盘设为只读会使所有分区只读，因此 `linux_*` 所在的整盘节点必须保持可写。root 仍可通过整盘节点改写其他分区或 GPT。

**处理**：编写适配本布局的版本与测试；文档明确它防止误操作，不是安全边界。原实现为 GPL-2.0-only，复用代码须保留许可证，否则独立重写。

## TD-006 UniXNU 启动发布链未实现、未验证

- 上游发布工具从 Android 启动镜像提取文件，不能直接用于 pacman 与 mkinitcpio。
- 上游要求内核支持 `abl_display_handover`（保留引导阶段的显示供电），否则拒绝发布。本项目需要等效检查。
- `Ext4Dxe.efi` 支持的 ext4 特性范围未确认，`mkfs.ext4` 的默认特性可能不兼容。
- `erhai-boot-healthy.service` 依赖 `display-manager.service`。Omarchy 4.6.2 依赖 `greetd`，需确认该别名存在。
- 上游 initramfs 不含 AW88261 ACF 与 AudioReach 拓扑，本项目契约要求包含，须核对加载时机与体积。

**处理**：M2 实现发布工具，用 ext4 镜像离线测试切换与检查点，再进行真机验证。
