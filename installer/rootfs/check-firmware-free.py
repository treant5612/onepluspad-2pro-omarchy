#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Fail if a root filesystem contains firmware that must not be published.

  check-firmware-free.py ROOT_DIRECTORY | TARBALL.tar.zst

firmware/manifest.json names every file the locally built opd2413-firmware
package installs. None of them may be present, by installed path or by content,
and some names are refused in any directory. The files that come from
linux-firmware-qcom are exempt.

linux-firmware-qcom also has a redistributable qcom/sm8750/gen80000_zap.mbn. It
is a different file from the vendor's qcom/sm8750/erhai/gen80000_zap.mbn, and is
accepted at that path only, if that package owns it.
"""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile

MANIFEST = Path(__file__).resolve().parents[2] / "firmware/manifest.json"
PACKAGE_SOURCE = "linux-firmware-qcom"
ZAP = "usr/lib/firmware/qcom/sm8750/gen80000_zap.mbn"
NAMES = {
    "gen80000_zap.mbn",
    "nt36536-xn242.bin",
    "adsp.mdt",
    "aw88261_acf.bin",
    "vpu35_4v.mbn",
    "gngbtfw20.mbn",
}
COMPRESSED = re.compile(r"\.(zst|xz|gz)$")
LOCAL_DB = re.compile(r"var/lib/pacman/local/(.+)-[^-/]+-[^-/]+/(files|desc)")


def directory_entries(root: Path):
    """(path, size, reader) of everything but directories, without following links."""

    def stop(error):
        raise error

    for base, dirs, files in os.walk(root, onerror=stop):
        links = [name for name in dirs if os.path.islink(os.path.join(base, name))]
        for name in files + links:
            path = Path(base, name)
            regular = path.is_file() and not path.is_symlink()
            size = path.stat().st_size if regular else None
            yield path.relative_to(root).as_posix(), size, path.read_bytes


def tarball_entries(path: Path):
    with subprocess.Popen(["zstd", "-dcq", "--", path], stdout=subprocess.PIPE) as proc:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as tar:
            for member in tar:
                if member.isdir():
                    continue
                # A hard link has no content of its own; its target is checked.
                yield (
                    member.name.removeprefix("./"),
                    member.size if member.isreg() else None,
                    lambda member=member: tar.extractfile(member).read(),
                )
        while proc.stdout.read(1 << 20):
            pass
    if proc.returncode:
        raise OSError(f"zstd failed on {path}")


def check(entries, manifest: dict) -> tuple[int, list[str]]:
    """The number of files and the problems found."""
    vendor = [f for f in manifest["files"] if f["source"] != PACKAGE_SOURCE]
    paths = {f"usr/lib/firmware/{f['install']}" for f in vendor}
    sizes = {f["size"] for f in vendor}
    hashes = {f["sha256"]: f["install"] for f in vendor}
    found = []
    count = 0
    zap_present = zap_owned = False
    for path, size, read in entries:
        count += 1
        plain = COMPRESSED.sub("", path)
        if plain == ZAP:
            zap_present = True
        elif plain.rpartition("/")[2] in NAMES or plain in paths:
            found.append(f"vendor firmware: {path}")
        match = LOCAL_DB.fullmatch(path)
        # A tar stream can be read only once per member.
        data = read() if size is not None and (size in sizes or match) else b""
        if size in sizes and (name := hashes.get(hashlib.sha256(data).hexdigest())):
            found.append(f"content of {name}: {path}")
        if match and match[1] == "opd2413-firmware":
            found.append(f"opd2413-firmware is installed: {path}")
        if match and match[1] == PACKAGE_SOURCE and match[2] == "files":
            zap_owned = ZAP in (COMPRESSED.sub("", line) for line in data.decode().splitlines())
    if zap_present and not zap_owned:
        found.append(f"not owned by {PACKAGE_SOURCE}: {ZAP}")
    return count, found


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    target = Path(sys.argv[1])
    entries = directory_entries(target) if target.is_dir() else tarball_entries(target)
    try:
        count, found = check(entries, json.loads(MANIFEST.read_text(encoding="utf-8")))
    except (OSError, tarfile.TarError) as exc:
        print(f"check-firmware-free: {exc}", file=sys.stderr)
        return 1
    if not count:
        found.append(f"{target} is empty")
    for problem in found:
        print(f"FAIL: {problem}", file=sys.stderr)
    if found:
        return 1
    print(f"no vendor firmware in {count} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
