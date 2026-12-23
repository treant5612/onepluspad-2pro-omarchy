#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Check built packages before they are published: metadata, forbidden firmware
# and the boot contract. Needs bsdtar and python3.
#
#   verify-packages.sh DIR
set -euo pipefail
shopt -s nullglob

dir=${1:?usage: verify-packages.sh DIR}
packages=("$dir"/*.pkg.tar.zst "$dir"/*.pkg.tar.xz)
[[ ${#packages[@]} -gt 0 ]] || { echo "no packages in $dir" >&2; exit 1; }

failures=0
fail() {
	echo "FAIL: $*" >&2
	failures=$((failures + 1))
}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

require() {
	local package=$1 path
	shift
	for path in "$@"; do
		grep -qxE -- "$path" "$tmp/list" || fail "${package##*/}: missing $path"
	done
}

for package in "${packages[@]}"; do
	bsdtar -tf "$package" >"$tmp/list" || { fail "unreadable: $package"; continue; }
	info=$(bsdtar -xOf "$package" .PKGINFO)
	name=$(sed -n 's/^pkgname = //p' <<<"$info")
	arch=$(sed -n 's/^arch = //p' <<<"$info")
	[[ $arch == aarch64 || $arch == any ]] || fail "$name: architecture $arch"
	grep -q '^license = ' <<<"$info" || fail "$name: no license"
	grep -q "^usr/share/licenses/$name/." "$tmp/list" || fail "$name: no license text"

	# The repository never carries firmware. The audio topology is the one
	# exception: it is compiled from BSD-3-Clause sources.
	firmware=$(grep '^usr/lib/firmware/.*[^/]$' "$tmp/list" |
		grep -vx 'usr/lib/firmware/qcom/sm8750/OnePlus-Pad-2-Pro-tplg.bin') || true
	[[ -z $firmware ]] || fail "$name contains firmware: $firmware"

	case $name in
	opd2413-firmware) fail 'opd2413-firmware must never be published' ;;
	linux-opd2413)
		require "$package" 'usr/lib/modules/[^/]+/vmlinuz' 'usr/lib/modules/[^/]+/pkgbase' \
			'usr/lib/modules/[^/]+/dtb/qcom/sm8750-erhai\.dtb' \
			'etc/mkinitcpio\.d/linux-opd2413\.preset'
		kernel=$(grep -xE 'usr/lib/modules/[^/]+/vmlinuz' "$tmp/list" || true)
		release=${kernel#usr/lib/modules/}
		release=${release%/vmlinuz}
		bsdtar -xOf "$package" "$kernel" >"$tmp/vmlinuz"
		bsdtar -xOf "$package" "usr/lib/modules/$release/dtb/qcom/sm8750-erhai.dtb" >"$tmp/dtb"
		python3 -I - "$(dirname "${BASH_SOURCE[0]}")/../../packages/opd2413-device/src/bin/opd2413-stage-boot" \
			"$tmp/vmlinuz" "$tmp/dtb" "$release" <<'PY' || fail "$name breaks the boot contract"
import importlib.machinery, importlib.util, pathlib, sys

# The same checks the tablet runs before publishing.
sys.dont_write_bytecode = True
tool, kernel, dtb, release = sys.argv[1:]
loader = importlib.machinery.SourceFileLoader("stage_boot", tool)
stage = importlib.util.module_from_spec(importlib.util.spec_from_loader("stage_boot", loader))
loader.exec_module(stage)
try:
    found = stage.check_kernel(pathlib.Path(kernel).read_bytes())
    stage.check_dtb(pathlib.Path(dtb).read_bytes())
except stage.StageError as exc:
    sys.exit(str(exc))
if found != release:
    sys.exit(f"vmlinuz is {found}, the module directory is {release}")
print(f"EFI stub, device tree and release {release} verified")
PY
		;;
	opd2413-audio)
		require "$package" 'usr/lib/firmware/qcom/sm8750/OnePlus-Pad-2-Pro-tplg\.bin' ;;
	opd2413-device)
		require "$package" 'usr/bin/(opd2413-stage-boot)' 'usr/bin/boot-switch' \
			'usr/lib/opd2413/ufs-guard' 'usr/lib/systemd/system/erhai-boot-healthy\.service' ;;
	opd2413-omarchy)
		if bsdtar -xOf "$package" usr/share/opd2413/pacman-opd2413.conf | grep -q '@REPO_URL@'; then
			fail "$name: repository address not filled in"
		fi ;;
	esac
	echo "checked $name"
done

[[ $failures -eq 0 ]] || { echo "$failures problem(s)" >&2; exit 1; }
