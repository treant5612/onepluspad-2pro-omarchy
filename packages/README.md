# 软件包

`[opd2413]` 源中的 PKGBUILD。固件包不在这里，由用户在本机生成，见[固件说明](../firmware/README.md)。

| 包 | 内容 | 架构 |
|---|---|---|
| `linux-opd2413`、`linux-opd2413-headers` | 锁定提交的内核、模块、设备树与头文件 | aarch64 |
| `opd2413-audio` | AudioReach 拓扑、ALSA UCM、WirePlumber 策略 | any |
| `opd2413-device` | 启动发布、`ufs-guard`、`boot-switch`、initramfs 固件钩子、pacman 保护、硬件配置 | aarch64 |
| `opd2413-omarchy` | Hyprland 平板设置、pacman 与 Snapper 模板、回退检查 | any |

## 构建

`src/` 存放受 Git 跟踪的源文件，而 makepkg 默认也用 `src/` 作工作目录，`makepkg -C` 会将其删除。因此**必须把 `BUILDDIR` 设到包目录之外**，否则 `prepare()` 会报错退出：

```sh
cd packages/opd2413-device
BUILDDIR=/tmp/opd2413-build makepkg -s
```

- `opd2413-omarchy` 还需要 `OPD2413_REPO_URL`，即 `[opd2413]` 源的 https 地址。CI 按所在仓库自动设置；本仓库不写默认值，以免指向他人可注册的地址。
- 运行时依赖写在 `package()` 中，`makepkg -s` 只安装构建依赖。
- 修改包内容后须增加 `pkgrel` 或 `pkgver`。CI 不会覆盖源中已发布的同版本文件。
- 升级内核时先改 `kernel/source.json`，再同步 `PKGBUILD` 中的 `_commit`、`pkgver` 与校验值。测试会检查两者一致。

CI 使用 [`tools/repo/`](../tools/repo/) 中的脚本在原生 ARM64 环境构建并发布。
