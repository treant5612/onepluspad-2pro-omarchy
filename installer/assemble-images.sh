#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Only use a trusted CI rootfs. Its mkinitcpio runs as root unless --initrd is supplied.
# Pass --sparse to include Android sparse images and their hashes for Windows fastboot.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
exec python3 -IB "$here/lib/assemble_images.py" "$@"
