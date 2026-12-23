# 工程与 AI 维护规范

适用于所有贡献者和 AI 代理。与其他文档冲突时，以本文件为准。

## 1. 设备安全红线

操作错误可能让平板永久无法启动。以下规则没有例外：

1. **不写 OEM 引导链与唯一数据分区**：ABL、XBL、TZ、HYP、`persist`、modem 及其他原厂固件和校准分区。
2. **不擦除 `boot_a`**：据上游说明，`boot_a` 缺少 AVB 尾部时，ABL 会拒绝 `fastboot boot`，这会断掉主要恢复途径。UniXNU 的启动程序也在这里，更新 Linux 内核不需要写它。
3. **不切换活动槽，不改 GPT**，除非设备所有者针对该次操作明确批准。
4. **保留 `ufs-guard`**：Linux 下内部 UFS 分区默认只读，按 GPT 分区名放行。不得为方便调试而整体关闭。

| 分区 | Linux 下的权限 |
|---|---|
| `linux_rootfs`、`linux_data` | 可写 |
| `macos_nvram` | 仅供 `boot-switch` 写启动计数 |
| `macos_esp` | 默认只读，更改启动配置时显式放行 |
| `userdata`、`macos` 及其余全部分区 | 只读 |

AI 代理在执行任何写设备的命令（`fastboot flash` / `erase`、`dd`、`mkfs`、`sgdisk` 等）之前，必须列出目标分区与恢复方法，并取得设备所有者对该次操作的确认。

## 2. UniXNU 启动契约

`UniXNU.efi` 通过只读的 `Ext4Dxe.efi`，从 **ext4** 分区 `linux_rootfs` 读取 `/boot/erhai/`。四个文件缺一不可，否则菜单不列出 Linux。

| 文件 | 要求 |
|---|---|
| `vmlinuz` | 未压缩的 ARM64 `Image`，含 PE/COFF EFI stub：`MZ`、偏移 56 处的 `ARMd`、PE machine `0xaa64`。不能是 `Image.gz` 或 `EFI_ZBOOT` 镜像 |
| `initrd.img` | 支持 Btrfs 根，并含[早期固件](firmware/README.md#所需固件) |
| `dtb` | `sm8750-erhai.dtb` |
| `cmdline` | 单行 ASCII：`root=PARTLABEL=linux_data rootflags=subvol=@ rw ...` |

更新流程必须按以下顺序执行，任一步失败即中止并保留当前版本：

1. 检查四个文件，确认内核版本与根文件系统中的模块一致。
2. 写入非活动目录（`erhai.a` 或 `erhai.b`），对每个文件和目录执行 `fsync`。
3. 创建临时符号链接，用 `rename` 原子替换 `/boot/erhai`。
4. `fsync` 父目录，再对它调用 `EXT4_IOC_CHECKPOINT`（`0x4004662B`）。

第 4 步不能省略，也不能忽略错误。`Ext4Dxe.efi` 不重放日志，未做检查点时可能读到旧内容；`sync` 不能替代它。

`erhai-boot-healthy.service` 在图形会话或 display manager 启动后运行 `boot-switch clear-attempts`，清零 `macos_nvram` 中的启动计数。不得提前到图形界面就绪之前，否则启动失败的系统会被误判为正常。

## 3. 防滚动更新损坏

1. **只用稳定源**：
   - Arch Linux ARM：`https://arm-stable-mirror.omarchy.org/$arch/$repo`
   - Omarchy：`https://pkgs.omarchy.org/stable/$arch`（`$arch` 为 `aarch64`）
   - 不混用 `edge`、`rc` 或上游滚动镜像。
2. **`[opd2413]` 排在所有源之前**，设备包以此覆盖同名包。
3. **`IgnorePkg` 屏蔽通用内核**，如 `linux-aarch64` 和 `linux-omarchy`。设备内核只由 `[opd2413]` 提供。
4. **`NoExtract` 必须包含**：
   ```ini
   NoExtract = etc/mkinitcpio.conf.d/00-omarchy-hooks.conf
   NoExtract = etc/mkinitcpio.conf.d/omarchy_hooks.conf
   NoExtract = etc/mkinitcpio.conf.d/thunderbolt_module.conf
   ```
   它只影响之后的解包，因此必须在首次安装 `omarchy-settings` 之前写入。
5. **保护 `/etc/pacman.conf`**：`omarchy refresh pacman` 会用模板覆盖它，随后立即执行 `pacman -Syyuu`。设备规则必须通过 Omarchy 的 `pre-refresh-pacman` 钩子在该事务之前恢复。
6. **升级前创建 Snapper 快照**。快照不包含 ext4 上的 `/boot/erhai`，回退时必须同时匹配内核与模块（[TD-003](docs/TECH-DEBT.md)）。
7. **内核只按提交升级**：修改 `kernel/source.json` 时使用 40 位 SHA，不跟踪分支，并重新验证配置合并结果。

## 4. 合规红线

1. **零固件二进制**：不提交 `.mbn`、`.fw`、`.bin`、`.elf`、`.img`、`.pkg.tar.zst` 或任何形式的专有固件，也不发布包含它们的产物。
2. **零个人与设备标识**：不提交序列号、MAC / 蓝牙地址、校准数据、Wi-Fi SSID、私有 IP、用户目录路径。日志须先脱敏。
3. **`.dev/` 永不跟踪**：私有笔记与原始证据放在 `.dev/` 或 `private/`。
4. **尊重许可证**：引入第三方代码时保留原许可证、版权声明与来源提交，并更新 `NOTICE`。GPL 代码不得改标为 MIT；没有许可证的代码不得复制。

误提交后仅删除文件不够，历史中仍有内容。立即停止推送并告知维护者。

## 5. 状态用语

[STATUS](docs/STATUS.md) 记录实现或验证结果时，只使用以下状态：

| 状态 | 含义 | 所需证据 |
|---|---|---|
| `待调研` | 方案或事实未确认 | 无 |
| `开发中` | 正在实现 | 代码或分支 |
| `离线通过` | 在开发机上通过检查 | 命令与结果 |
| `CI通过` | GitHub Actions 通过 | 运行链接 |
| `真机启动` | 在 OPD2413 上启动，功能未逐项验证 | 提交、日期、脱敏启动日志 |
| `真机通过` | 该功能在 OPD2413 上按步骤验证通过 | 提交、日期、步骤、结果 |
| `真机失败` | 真机验证失败 | 提交、日期、现象 |

尚未进入流程的硬件项目标为 `规划中` 或 `待验证`，这两个词不表示任何结果。

- **没有真机证据，不得使用 `真机*` 状态。** 编译通过、模拟器运行、上游项目的结果都不算。
- 引用上游结果时写明"上游报告"。
- 状态对应具体提交；相关代码变化后须重新验证。

## 6. 工作方式

- 提交前运行 `./tests/check-repo.sh`，如实报告失败与跳过的步骤。
- 不确定的硬件事实先查锁定提交中的设备树与驱动，不要猜测。
- 修复根因，不用延时、重试或关闭检查来掩盖问题。
- 临时方案登记到 [TECH-DEBT](docs/TECH-DEBT.md)。
- 提交信息采用 `type(scope): summary`。
