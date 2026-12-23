#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Create an Arch Linux ARM build root from the stable mirror. Run as root on an
# aarch64 host that has pacman, pacstrap (arch-install-scripts), curl and gpg.
#
#   bootstrap-chroot.sh ROOT
#
# Nothing is trusted because of where it was downloaded: the packages must be
# signed by the keys named here.
set -euo pipefail

root=${1:?usage: bootstrap-chroot.sh ROOT}
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

CORE=https://arm-stable-mirror.omarchy.org/aarch64/core
OMARCHY=https://pkgs.omarchy.org/stable/aarch64
# Arch Linux ARM Build System <builder@archlinuxarm.org>
ALARM_KEY=68B3537F39A313B3E574D06777193F152BDBE6A6
# Omarchy <pkgs@omarchy.org>: the current and the 2026 package signing key
OMARCHY_KEYS=(
	40DFB630FF42BCFFB047046CF0134EE680CAC571
	0C370F6E842C95CE724A651F8421F6BC798B6132
)

[[ $EUID -eq 0 ]] || { echo 'root is required' >&2; exit 1; }
[[ $(uname -m) == aarch64 ]] || { echo 'an aarch64 host is required' >&2; exit 1; }
if [[ -e $root ]]; then
	echo "$root already exists" >&2
	exit 1
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# Name of the newest package file for a package in a repository database.
package_file() {
	local db=$1 name=$2
	bsdtar -xOf "$db" "$name-[0-9]*/desc" |
		awk -v want="$name" '
			/^%FILENAME%$/ { getline file }
			/^%NAME%$/ { getline name; if (name == want) print file }'
}

fetch_keyring() {
	local server=$1 db=$2 package=$3 keyring=$4 file
	curl -fsSL --retry 3 -o "$tmp/$db.db" "$server/$db.db"
	file=$(package_file "$tmp/$db.db" "$package")
	[[ $file =~ ^[A-Za-z0-9._+:-]+$ ]] || { echo "no $package in [$db]" >&2; exit 1; }
	curl -fsSL --retry 3 -o "$tmp/$package.pkg" "$server/$file"
	bsdtar -xOf "$tmp/$package.pkg" "usr/share/pacman/keyrings/$keyring.gpg" >"$tmp/$keyring.gpg"
}

fetch_keyring "$CORE" core archlinuxarm-keyring archlinuxarm
fetch_keyring "$OMARCHY" omarchy omarchy-keyring omarchy

gpgdir=$tmp/gnupg
install -d -m 700 "$gpgdir"
pacman-key --gpgdir "$gpgdir" --init
pacman-key --gpgdir "$gpgdir" --add "$tmp/archlinuxarm.gpg" "$tmp/omarchy.gpg"
for key in "$ALARM_KEY" "${OMARCHY_KEYS[@]}"; do
	# Fails unless the keyring really contains this fingerprint.
	pacman-key --gpgdir "$gpgdir" --lsign-key "$key"
done

sed "/^\[options\]/a GPGDir = $gpgdir" "$here/pacman-build.conf" >"$tmp/pacman.conf"
mkdir -p "$root"
# -M and -G: the host's mirror list and keyring must not end up in the root.
pacstrap -C "$tmp/pacman.conf" -M -G "$root" \
	base-devel git gnupg archlinuxarm-keyring omarchy-keyring

install -m 644 "$here/pacman-build.conf" "$root/etc/pacman.conf"
arch-chroot "$root" pacman-key --init
arch-chroot "$root" pacman-key --populate archlinuxarm omarchy
arch-chroot "$root" useradd --create-home builder
echo 'builder ALL=(root) NOPASSWD: /usr/bin/pacman' >"$root/etc/sudoers.d/builder"
chmod 440 "$root/etc/sudoers.d/builder"
