#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Build the firmware-free Arch Linux ARM root filesystem. Run as root on an
# aarch64 host with the tools tools/repo/bootstrap-chroot.sh needs, plus GNU tar,
# zstd, python3 and systemctl.
#
#   build-base-rootfs.sh [--profile minimal|omarchy] [--out-dir DIR]
#                        [--repo-url URL] [--version VERSION]
#   build-base-rootfs.sh [--profile ...] --print-packages
#
# minimal is a console system with SSH for the first hardware tests; omarchy
# (default) is the desktop. OPD2413_REPO_URL is the same as --repo-url.
# The work directory is created in TMPDIR (default /var/tmp).
#
# The result cannot boot yet: the initramfs needs firmware that must not be
# published. It is created when the images are assembled locally, see
# docs/INSTALL.md.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd "$here/../.." && pwd)

die() {
	echo "build-base-rootfs: $*" >&2
	exit 1
}
usage() {
	sed -n '4,/^set /{/^set /d;s/^# \{0,1\}//;p}' "${BASH_SOURCE[0]}"
}

out=out/rootfs
profile=omarchy
version=$(date -u +%Y%m%d)
repo_url=${OPD2413_REPO_URL:-}
print_packages=0
while [[ $# -gt 0 ]]; do
	case $1 in
	--out-dir | --repo-url | --version | --profile)
		[[ $# -ge 2 && -n $2 ]] || die "$1 needs a value"
		case $1 in
		--out-dir) out=$2 ;;
		--repo-url) repo_url=$2 ;;
		--version) version=$2 ;;
		--profile) profile=$2 ;;
		esac
		shift 2
		;;
	--print-packages) print_packages=1; shift ;;
	-h | --help) usage; exit 0 ;;
	*) die "unknown option: $1 (see --help)" ;;
	esac
done
[[ $profile == minimal || $profile == omarchy ]] || die "unknown profile: $profile"
# The version becomes part of a file name, which GitHub must not have to rename.
[[ $version =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || die "invalid version: $version"
[[ -z $repo_url || $repo_url =~ ^https://[A-Za-z0-9._/-]+$ ]] || die "not an https address: $repo_url"

mapfile -t packages < <(awk -v profile="$profile" '
	/^# @profile / { active = ($3 == "minimal" || $3 == profile); next }
	{ sub(/#.*/, ""); gsub(/[[:space:]]/, "") }
	$0 != "" && active
' "$here/packages.list")
[[ ${#packages[@]} -gt 0 ]] || die 'packages.list is empty'
if [[ $print_packages -eq 1 ]]; then
	printf '%s\n' "${packages[@]}"
	exit 0
fi

[[ $EUID -eq 0 ]] || die 'root is required'
[[ $(uname -m) == aarch64 ]] || die 'an aarch64 host is required'
for tool in arch-chroot findmnt pacstrap python3 sha256sum systemctl tar zstd; do
	command -v "$tool" >/dev/null || die "$tool is required"
done
mkdir -p "$out"
out=$(cd "$out" && pwd)

work=$(mktemp -d "${TMPDIR:-/var/tmp}/opd2413-rootfs.XXXXXX")
cleanup() {
	# Never delete through a mount that is still there.
	if findmnt -rno TARGET | grep -qF "$work/"; then
		echo "still mounted, not removed: $work" >&2
	else
		rm -rf --one-file-system "${work:?}"
	fi
}
trap cleanup EXIT

# 1. Build tools: an Arch root with a keyring that holds the verified package
# signing keys. The new system is built inside it with its pacman.
tools=$work/tools
ROOT=$tools/rootfs
"$repo/tools/repo/bootstrap-chroot.sh" "$tools"
in_tools() { arch-chroot "$tools" "$@"; }
in_root() { arch-chroot "$ROOT" "$@"; }
in_tools pacman -Syu --noconfirm --needed arch-install-scripts

conf=$work/pacman.conf
cp "$here/pacman-rootfs.conf" "$conf"
if [[ -n $repo_url ]]; then
	sed -i "/^\[opd2413\]/,/^Server/s|^Server = .*|Server = $repo_url|" "$conf"
fi

# The build differs from the shipped configuration only in two disabled hooks:
# without opd2413-firmware no initramfs can be made, and there is no boot volume.
hooks=/etc/rootfs-hooks
mkdir "$tools$hooks"
ln -s /dev/null "$tools$hooks/90-mkinitcpio-install.hook"
ln -s /dev/null "$tools$hooks/95-opd2413-stage-boot.hook"
sed "/^\[options\]/a HookDir = $hooks" "$conf" >"$tools/etc/pacman-rootfs.conf"

# 2. Resolve everything before anything is downloaded, then install.
mkdir "$tools/resolve" "$ROOT"
in_tools pacman --config /etc/pacman-rootfs.conf --dbpath /resolve -Sy
if ! in_tools pacman --config /etc/pacman-rootfs.conf --dbpath /resolve \
	-Sp --print-format %n "${packages[@]}" >"$work/resolved"; then
	die 'the packages cannot be resolved (if linux-opd2413 is missing, publish it with build-repo.yml)'
fi
if grep -xE 'opd2413-firmware|linux-aarch64(-headers)?|linux-omarchy|limine.*' "$work/resolved"; then
	die 'the packages above must not be installed'
fi
# -M and -G: the build root's mirror list and keyring stay out of the image.
in_tools pacstrap -C /etc/pacman-rootfs.conf -M -G /rootfs "${packages[@]}"

# 3. pacman configuration for the installed system.
sed '/^ParallelDownloads/a DownloadUser = alpm\nCheckSpace' "$conf" >"$ROOT/etc/pacman.conf"
chmod 644 "$ROOT/etc/pacman.conf"
# shellcheck disable=SC2016
echo 'Server = https://arm-stable-mirror.omarchy.org/$arch/$repo' >"$ROOT/etc/pacman.d/mirrorlist"
# pacman-guard restores the section from here, so it keeps the same address.
install -d "$ROOT/etc/opd2413"
sed -n '/^\[opd2413\]/,/^Server/p' "$conf" >"$ROOT/etc/opd2413/pacman-opd2413.conf"

# 4. and 6. fstab and the first-boot units.
install -m 644 "$here/overlay/etc/fstab" "$ROOT/etc/fstab"
install -m 644 -t "$ROOT/etc/systemd/system" "$here"/overlay/etc/systemd/system/*.service
install -Dm755 -t "$ROOT/usr/local/lib/opd2413" "$here/overlay/usr/local/lib/opd2413/firstboot-resize"
install -d "$ROOT/boot/erhai-vol" "$ROOT/var/lib/opd2413"
install -d -m 750 "$ROOT/.snapshots"
touch "$ROOT"/var/lib/opd2413/.{resize,keyring}-pending

# 5. Kernel command line.
install -m 644 "$ROOT/etc/opd2413/cmdline.example" "$ROOT/etc/opd2413/cmdline"

# Snapshots around every pacman transaction (AGENTS.md section 3).
install -Dm640 "$repo/packages/opd2413-omarchy/src/snapper-root.conf" "$ROOT/etc/snapper/configs/root"
install -d "$ROOT/etc/conf.d"
echo 'SNAPPER_CONFIGS="root"' >"$ROOT/etc/conf.d/snapper"

echo 'LANG=C.UTF-8' >"$ROOT/etc/locale.conf"
echo 'KEYMAP=us' >"$ROOT/etc/vconsole.conf"
echo 'opd2413' >"$ROOT/etc/hostname"

# 7. Services.
units=(
	NetworkManager.service
	bluetooth.service
	systemd-timesyncd.service
	snapper-cleanup.timer
	opd2413-pstore-keep.service
	erhai-boot-healthy.service
	opd2413-firstboot-resize.service
	opd2413-firstboot-keyring.service
)
if [[ $profile == minimal ]]; then
	units+=(sshd.service)
	# There is no display manager, which erhai-boot-healthy requires.
	systemctl --root="$ROOT" set-default multi-user.target
else
	# Omarchy asks for the owner's account on tty1 before greetd starts.
	# omarchy-apply-system is not used: it would queue the boot setup for
	# Snapdragon laptops, which replaces this device's boot chain.
	provisioning=$ROOT/usr/share/omarchy/install/provisioning
	install -m 644 "$provisioning/omarchy-provision-owner.service" "$ROOT/etc/systemd/system/"
	install -Dm644 /dev/null "$ROOT/var/lib/omarchy/provisioning/pending"
	in_root env OMARCHY_PATH=/usr/share/omarchy omarchy-system-login --reset
	in_root env OMARCHY_PATH=/usr/share/omarchy USER=root omarchy-apply-lock
	units+=(greetd.service omarchy-provision-owner.service
		power-profiles-daemon.service systemd-oomd.service)
fi
systemctl --root="$ROOT" enable "${units[@]}"

# Nothing that must be unique or secret may be shared by all installations.
rm -rf "${ROOT:?}/etc/pacman.d/gnupg" "${ROOT:?}"/etc/ssh/ssh_host_* \
	"${ROOT:?}/var/lib/systemd/random-seed" "${ROOT:?}/var/lib/dbus/machine-id"
# Empty, not missing: a new ID is made, without the first-boot questions.
: >"$ROOT/etc/machine-id"
in_root passwd --lock root
find "${ROOT:?}/var/cache/pacman/pkg" "${ROOT:?}/tmp" "${ROOT:?}/var/tmp" -xdev -mindepth 1 -delete
rm -rf "${ROOT:?}/var/lib/pacman/sync"
rm -f "${ROOT:?}/var/log/pacman.log" "${ROOT:?}"/etc/pacman.conf.pac* "${ROOT:?}"/etc/pacman.d/mirrorlist.pac*

# 8. Verification.
failures=0
check() {
	local label=$1
	shift
	if "$@"; then
		echo "ok: $label"
	else
		echo "FAIL: $label" >&2
		failures=$((failures + 1))
	fi
}
absent() {
	local path
	for path in "$@"; do
		[[ ! -e $path && ! -L $path ]] || { echo "exists: ${path#"$ROOT"}" >&2; return 1; }
	done
}
pacman_rules() {
	local repos rule
	repos=$(sed -n 's/^\[\(.*\)\]$/\1/p' "$ROOT/etc/pacman.conf" | tr '\n' ' ')
	[[ $repos == 'options opd2413 omarchy core extra alarm ' ]] || return 1
	for rule in 'IgnorePkg = linux-aarch64 linux-aarch64-headers linux-omarchy' \
		'NoExtract = etc/mkinitcpio.conf.d/00-omarchy-hooks.conf' \
		'NoExtract = etc/mkinitcpio.conf.d/omarchy_hooks.conf' \
		'NoExtract = etc/mkinitcpio.conf.d/thunderbolt_module.conf'; do
		grep -qxF "$rule" "$ROOT/etc/pacman.conf" || return 1
	done
	in_root /usr/lib/opd2413/pacman-guard --check
}
units_enabled() {
	local unit
	for unit in "${units[@]}"; do
		systemctl --root="$ROOT" is-enabled --quiet "$unit" || { echo "not enabled: $unit" >&2; return 1; }
	done
}
check 'package dependencies' in_tools pacman --config /etc/pacman-rootfs.conf --root /rootfs -Dk
check 'excluded mkinitcpio settings are absent' absent \
	"$ROOT"/etc/mkinitcpio.conf.d/{00-omarchy-hooks,omarchy_hooks,thunderbolt_module}.conf
check 'pacman.conf rules' pacman_rules
check 'kernel command line' cmp "$repo/packages/opd2413-device/src/etc/cmdline.example" "$ROOT/etc/opd2413/cmdline"
check 'units enabled' units_enabled
check 'no initramfs' absent "$ROOT/boot/initramfs-linux-opd2413.img"
check 'no shared secrets' absent "$ROOT/etc/pacman.d/gnupg" "$ROOT"/etc/ssh/ssh_host_{rsa,ecdsa,ed25519}_key
check 'no vendor firmware' python3 "$here/check-firmware-free.py" "$ROOT"
[[ $failures -eq 0 ]] || die "$failures check(s) failed"
if findmnt -rno TARGET | grep -F "$ROOT/"; then
	die 'the filesystems above are still mounted in the new root'
fi

# 9. Artifacts.
name=opd2413-$profile-base-$version-aarch64
in_tools pacman --config /etc/pacman-rootfs.conf --root /rootfs -Q >"$out/$name.manifest"
# Extended attributes hold file capabilities.
tar -C "$ROOT" --numeric-owner --acls --xattrs --xattrs-include='*' --sort=name -cf - . |
	zstd -T0 -10 -qf -o "$out/$name.tar.zst"
(cd "$out" && sha256sum "$name.tar.zst" "$name.manifest" >"$name.sha256")
echo "built $out/$name.tar.zst"
