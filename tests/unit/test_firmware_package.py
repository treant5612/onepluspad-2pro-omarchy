# SPDX-License-Identifier: MIT
"""The local firmware packager, run on made-up files with a made-up manifest."""

import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tarfile
import tempfile
import unittest

import support

BUILD = support.REPO / "firmware/build-local-firmware-pkg.sh"
VENDOR = b"synthetic vendor firmware\n"
MODEM = b"synthetic modem firmware\n"
PANEL = b"synthetic touch firmware\n"
WIFI = b"synthetic board data\n"


def dtbo(node: str, prop: str, values: list[bytes]) -> bytes:
    """An Android DTBO image with one overlay per value."""
    blobs = []
    for value in values:
        def pad(data):
            return data + b"\0" * (-len(data) % 4)
        body = struct.pack(">I", 1) + pad(b"\0")
        body += struct.pack(">I", 1) + pad(node.encode() + b"\0")
        body += struct.pack(">3I", 3, len(value), 0) + pad(value)
        body += struct.pack(">3I", 2, 2, 9)
        strings = prop.encode() + b"\0"
        total = 40 + len(body) + len(strings)
        blobs.append(struct.pack(">10I", 0xD00DFEED, total, 40, 40 + len(body), 40, 17, 16, 0,
                                 len(strings), len(body)) + body + strings)
    start = 32 + 32 * len(blobs)
    table = b""
    offset = start
    for blob in blobs:
        table += struct.pack(">8I", len(blob), offset, *[0] * 6)
        offset += len(blob)
    header = struct.pack(">8I", 0xD7B7AB1E, offset, 32, 32, len(blobs), 32, 4096, 0)
    return header + table + b"".join(blobs)


@unittest.skipUnless(shutil.which("zstd"), "zstd is not installed")
class FirmwarePackage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.rom = self.tmp / "rom"
        self.put(self.rom / "vendor/firmware/dsp.x", VENDOR)
        self.put(self.rom / "modem/image/wifi.x", MODEM)
        self.put(self.rom / "dtbo.img", dtbo("panel", "touch-data", [b"another panel", PANEL]))
        self.put(self.tmp / "rocknix/wifi/board.x", WIFI)
        self.manifest = self.tmp / "manifest.json"
        self.write_manifest([
            self.item("stock", "qcom/dsp.x", VENDOR, "vendor", "firmware/dsp.x", True),
            self.item("stock", "ath/wifi.x", MODEM, "modem", "image/wifi.x", False),
            self.item("stock", "touch.x", PANEL, "dtbo", "panel/touch-data", True),
            self.item("rocknix", "ath/board.x", WIFI, None, "wifi/board.x", False),
        ])

    @staticmethod
    def put(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    @staticmethod
    def item(source, install, data, partition, source_path, early):
        item = {"install": install, "source": source, "source_path": source_path,
                "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "initramfs": early}
        if partition:
            item["source_partition"] = partition
        return item

    def write_manifest(self, files):
        self.files = files
        self.manifest.write_text(json.dumps({
            "schema_version": 1,
            "device": {"model": "OPD2413"},
            "sources": {
                "stock": {"type": "stock-ota", "version": "OPD2413_11.C.34_1340_202607031844"},
                "rocknix": {"type": "git", "url": "https://github.com/ROCKNIX/extra-firmware",
                            "version": "0" * 40},
            },
            "files": files,
        }))

    def build(self, *origin, env=None):
        origin = origin or ("--rom-dir", self.rom, "--rocknix-dir", self.tmp / "rocknix")
        result = subprocess.run(
            [str(BUILD), *map(str, origin), "--manifest", str(self.manifest),
             "--out", str(self.tmp / "out"), "--work", str(self.tmp / "work")],
            capture_output=True, text=True, env={**os.environ, **(env or {})})
        self.assertTrue((self.tmp / "work").is_dir(), result.stderr)
        self.assertEqual(list((self.tmp / "work").iterdir()), [], "scratch files left behind")
        return result

    def package(self):
        path = self.tmp / "out/opd2413-firmware-11.C.34.1340-1-any.pkg.tar.zst"
        raw = subprocess.run(["zstd", "-dqc", str(path)], stdout=subprocess.PIPE, check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            names = tar.getnames()
            files = {m.name: tar.extractfile(m).read() for m in tar.getmembers() if m.isfile()}
        return names, files

    def refused(self, message, *origin, env=None):
        result = self.build(*origin, env=env)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(message, result.stderr)
        self.assertFalse((self.tmp / "out").exists())

    def test_builds_a_package(self):
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        names, files = self.package()
        self.assertEqual(names[:2], [".PKGINFO", ".MTREE"])
        self.assertIn(b"pkgname = opd2413-firmware\n", files[".PKGINFO"])
        self.assertIn(b"pkgver = 11.C.34.1340-1\n", files[".PKGINFO"])
        firmware = {n.removeprefix("usr/lib/firmware/"): data for n, data in files.items()
                    if n.startswith("usr/lib/firmware/")}
        self.assertEqual(firmware, {"qcom/dsp.x": VENDOR, "ath/wifi.x": MODEM,
                                    "touch.x": PANEL, "ath/board.x": WIFI})
        early = files["usr/share/opd2413/early-firmware.list"].decode().splitlines()[1:]
        self.assertEqual(early, ["qcom/dsp.x", "touch.x"])

    def test_refuses_wrong_or_missing_files(self):
        path = self.rom / "vendor/firmware/dsp.x"
        path.write_bytes(VENDOR.upper())
        self.refused("SHA-256 does not match")
        path.write_bytes(VENDOR + b"x")
        self.refused("size is")
        path.unlink()
        self.refused("not found")
        path.symlink_to("/etc/hostname")
        self.refused("points outside")

    def test_refuses_unsafe_install_paths(self):
        for name in ("../../etc/passwd", "/etc/passwd", "a/../b"):
            with self.subTest(name):
                self.write_manifest([{**self.files[0], "install": name}])
                result = self.build_without_work()
                self.assertEqual(result.returncode, 1)
                self.assertIn("unsafe path", result.stderr)

    def build_without_work(self):
        (self.tmp / "work").mkdir(exist_ok=True)
        return self.build()

    def test_wifi_source_must_be_chosen(self):
        self.refused("--fetch-rocknix", "--rom-dir", self.rom)

    def fake_adb(self, model="OPD2413", uid="0"):
        """An adb that serves self.rom, logs commands and refuses unknown ones."""
        fake = self.tmp / "bin/adb"
        fake.parent.mkdir(exist_ok=True)
        fake.write_text(f"""#!/bin/bash
printf '%s\\n' "$*" >>{self.tmp}/adb.log
case "$*" in
"shell getprop ro.product.model") echo {model} ;;
"shell getprop ro.boot.slot_suffix") echo _b ;;
"exec-out su -c 'id'") echo "uid={uid}(user)" ;;
"exec-out su -c 'cat /dev/block/by-name/dtbo_b'") cat {self.rom}/dtbo.img ;;
"exec-out su -c 'cat /vendor/firmware/dsp.x'") cat {self.rom}/vendor/firmware/dsp.x ;;
*) echo "unexpected: $*" >&2; exit 1 ;;
esac
""")
        fake.chmod(0o755)
        return {"PATH": f"{fake.parent}:{os.environ['PATH']}"}

    def test_adb_only_reads(self):
        self.write_manifest([f for f in self.files if f.get("source_partition") != "modem"])
        origin = ("--adb", "--rocknix-dir", self.tmp / "rocknix")
        self.refused("not OPD2413", *origin, env=self.fake_adb(model="OTHER"))
        self.refused("root is not available", *origin, env=self.fake_adb(uid="2000"))
        result = self.build(*origin, env=self.fake_adb())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.package()[1]["usr/lib/firmware/touch.x"], PANEL)
        for line in (self.tmp / "adb.log").read_text().splitlines():
            self.assertRegex(line, r"^(shell getprop [a-z._]+|exec-out su -c '(id|cat /[\w./-]+)')$")


if __name__ == "__main__":
    unittest.main()
