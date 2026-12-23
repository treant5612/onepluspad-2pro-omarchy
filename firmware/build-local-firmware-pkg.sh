#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Build the opd2413-firmware package on this computer from firmware you are
# entitled to use. The result contains proprietary files: do not share it.
#
#   build-local-firmware-pkg.sh --rom-dir DIR --fetch-rocknix
#   build-local-firmware-pkg.sh --adb --fetch-rocknix
#
# --rom-dir DIR       unpacked official ROM: modem.img, vendor.img, odm.img,
#                     dtbo.img and bluetooth.img, or directories modem/, vendor/
#                     and so on with their contents
# --adb               read the same files from your rooted tablet running
#                     ColorOS. Only reads; nothing is written to the tablet.
#                     Set ANDROID_SERIAL if several devices are connected.
# --fetch-rocknix     download the pinned Wi-Fi files from ROCKNIX
# --rocknix-dir DIR   use a local checkout of ROCKNIX/extra-firmware instead
# --stock-wifi-board  use the tablet's own Wi-Fi board data in place of the data
#                     ROCKNIX ships for another device (untested, TD-002)
# --out DIR           where to put the package (default: out/)
# --work DIR          scratch space, emptied at the end (default: a new
#                     directory in work/; vendor.img needs a few GB)
#
# Every file must match the size and SHA-256 in manifest.json; one mismatch
# aborts the build. Needs python3 and zstd, plus fsck.erofs (erofs-utils) for
# .img files of vendor and odm, mcopy (mtools) for modem and bluetooth, and
# adb for --adb. Works on any Linux distribution, including WSL2.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(dirname "$here")

usage() {
	sed -n '3,/^set -euo/{/^set -euo/d;s/^# \{0,1\}//;p}' "${BASH_SOURCE[0]}"
}

for arg in "$@"; do
	case $arg in
	-h | --help)
		usage
		exit 0
		;;
	esac
done
if [[ $# -eq 0 ]]; then
	usage >&2
	exit 2
fi

for tool in python3 zstd; do
	command -v "$tool" >/dev/null || {
		echo "missing tool: $tool" >&2
		exit 1
	}
done

# -I keeps modules planted next to the inputs or in the current directory out.
exec python3 -I "$here/lib/local_firmware_pkg.py" --repo "$repo" "$@"
