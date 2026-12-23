#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Build the opd2413-firmware package on this computer from firmware you are
# entitled to use. The result contains proprietary files: do not share it.
#
#   build-local-firmware-pkg.sh --rom-dir DIR --fetch-rocknix
#   build-local-firmware-pkg.sh --modem-dir DIR --fetch-upstream
#   build-local-firmware-pkg.sh --adb --fetch-rocknix
#   build-local-firmware-pkg.sh --extra-dir DIR --check-coverage
#
# --rom-dir DIR       unpacked official ROM: modem.img, vendor.img, odm.img,
#                     dtbo.img and bluetooth.img, or directories modem/, vendor/
#                     and so on with their contents
# --modem-dir DIR     use this tablet's read-only modem_a mount or extracted
#                     image/ for both DSPs, their metadata and SoCCP. Check
#                     split ELF segments and record local sizes and SHA-256.
#                     No fallback for this set. Supply other files as usual.
# --adb               read the same files from your rooted tablet running
#                     ColorOS. Only reads; nothing is written to the tablet.
#                     Set ANDROID_SERIAL if several devices are connected.
# --fetch-rocknix     download the pinned Wi-Fi files from ROCKNIX
# --rocknix-dir DIR   use a local checkout of ROCKNIX/extra-firmware instead
# --stock-wifi-board  use the tablet's own Wi-Fi board data in place of the data
#                     ROCKNIX ships for another device (untested, TD-002)
# --extra-dir DIR     search recursively by name and verify bytes (repeatable)
# --fetch-upstream    fetch remaining vendor files from the pinned commit
# --upstream-dir DIR  use a local upstream mirror instead of the network
# --check-coverage    report found and missing files without packaging
# --out, --out-dir DIR  where to put the package (default: out/)
# --work DIR          scratch space, emptied at the end (default: a new
#                     directory in work/; vendor.img needs a few GB)
#
# Outside the explicit --modem-dir set, every file must match the size and
# SHA-256 in manifest.json. Needs python3 and zstd, plus fsck.erofs (erofs-utils) for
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

# -I keeps modules planted next to the inputs or in the current directory out.
exec python3 -I "$here/lib/local_firmware_pkg.py" --repo "$repo" "$@"
