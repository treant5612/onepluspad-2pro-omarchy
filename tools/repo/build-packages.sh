#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Build packages inside a root made by bootstrap-chroot.sh. Run as root.
#
#   build-packages.sh ROOT OUT SELECTION
#
# SELECTION is all, userspace (audio, device and omarchy) or one directory name
# under packages/. OPD2413_REPO_URL must be set: opd2413-omarchy contains it.
set -euo pipefail

root=${1:?usage: build-packages.sh ROOT OUT SELECTION}
out=${2:?usage: build-packages.sh ROOT OUT SELECTION}
selection=${3:?usage: build-packages.sh ROOT OUT SELECTION}
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)

userspace=(opd2413-audio opd2413-device opd2413-omarchy)
case $selection in
all) packages=(linux-opd2413 "${userspace[@]}") ;;
userspace) packages=("${userspace[@]}") ;;
linux-opd2413 | opd2413-audio | opd2413-device | opd2413-omarchy) packages=("$selection") ;;
*)
	echo "unknown selection: $selection" >&2
	exit 2
	;;
esac
: "${OPD2413_REPO_URL:?set it to the https address of the [opd2413] repository}"

# Build from a copy: the builder needs no access to the checkout or to .git.
mkdir -p "$root/build/out"
tar -C "$repo" -c LICENSE kernel packages | tar -C "$root/build" -x
arch-chroot "$root" chown -R builder:builder /build

for package in "${packages[@]}"; do
	echo "::group::$package"
	arch-chroot "$root" runuser -u builder -- env \
		BUILDDIR=/build/work PKGDEST=/build/out SRCDEST=/build/work \
		MAKEFLAGS="-j$(nproc)" OPD2413_REPO_URL="$OPD2413_REPO_URL" \
		PACKAGER='onepluspad-2pro-omarchy CI <noreply@github.com>' \
		SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(date +%s)}" \
		bash -ec 'mkdir -p "$BUILDDIR"; cd "/build/packages/$1"; makepkg -s --noconfirm' \
		makepkg "$package"
	echo '::endgroup::'
	# A kernel tree with debug information takes most of a runner's disk.
	rm -rf "${root:?}/build/work/$package"
done

mkdir -p "$out"
cp "$root"/build/out/*.pkg.tar.* "$out/"
