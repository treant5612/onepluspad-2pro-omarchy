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
from unittest import mock

import support

BUILD = support.REPO / "firmware/build-local-firmware-pkg.sh"
VENDOR = b"synthetic vendor firmware\n"
MODEM = b"synthetic modem firmware\n"
PANEL = b"synthetic touch firmware\n"
WIFI = b"synthetic board data\n"
ERHAI = "qcom/sm8750/erhai"


def split_modem():
    """ELF32 headers with embedded metadata, a BSS gap and one split load."""
    files = {name: b"synthetic" for name in
             ("soccp.mbn", "adspr.jsn", "adsps.jsn", "adspua.jsn", "battmgr.jsn", "cdspr.jsn")}
    for stem, index in (("adsp", 24), ("cdsp", 3), ("adsp_dtb", 2), ("cdsp_dtb", 2)):
        count = index + 3
        header_size = 52 + 32 * count
        header = struct.pack("<16sHH5I6H", b"\x7fELF\x01\x01\x01", 2, 164, 1, 0, 52, 0, 0,
                             52, 32, count, 0, 0, 0)
        header += struct.pack("<8I", 0, 0, 0, 0, header_size, 0, 0x07000000, 0)
        header += struct.pack("<8I", 1, 0, 0, 0, 0, 4096, 0, 0) * (index - 1)
        header += struct.pack("<8I", 1, 4096, 0, 0, len(MODEM), 4096, 0, 0)
        header += struct.pack("<8I", 1, 0, 0, 0, 0, 4096, 0, 0)
        header += struct.pack("<8I", 0, 8192, 0, 0, 4, 4, 0x02000000, 0)
        files[f"{stem}.mdt"] = header + b"hash"
        files[f"{stem}.b00"] = header
        files[f"{stem}.b{index:02d}"] = MODEM
        files[f"{stem}.b{index + 2:02d}"] = b"hash"
    return files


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

    def modem_inputs(self):
        self.write_manifest([self.files[0], self.item("stock", f"{ERHAI}/adsp.b25", MODEM,
                                                      "modem", "image/adsp.b25", True)])
        image = self.tmp / "modem_a/image"
        for name, data in split_modem().items():
            self.put(image / name, data)
        self.put(image / "adsp.backup", VENDOR)
        self.put(image / "unrelated.jsn", VENDOR)
        return image

    def test_device_modem_package_and_assembler(self):
        image = self.modem_inputs()
        (image / "adsp.b24").rename(image / "ADSP.B24")
        mirror = self.tmp / "mirror"
        self.put(mirror / "qcom/dsp.x", VENDOR)
        for directory in (image.parent, image):
            result = self.build("--modem-dir", directory, "--upstream-dir", mirror)
            self.assertEqual(result.returncode, 0, result.stderr)
        _, files = self.package()
        expected = {f"{ERHAI}/{name}": data for name, data in split_modem().items()}
        expected["qcom/dsp.x"] = VENDOR
        share = "usr/share/opd2413"
        self.assertEqual(files[f"{share}/early-firmware.list"].decode().splitlines()[1:], sorted(expected))
        self.assertEqual({n.removeprefix("usr/lib/firmware/"): d for n, d in files.items()
                          if n.startswith("usr/lib/firmware/")}, expected)
        manifest = json.loads(files[f"{share}/firmware-manifest.json"])
        for item in manifest["files"]:
            blob = expected[item["install"]]
            self.assertEqual(item["sha256"], hashlib.sha256(blob).hexdigest())
            self.assertEqual(item["size"], len(blob))

        assembler = support.load("assemble_images", support.REPO / "installer/lib/assemble_images.py")
        assembler.REPO = self.tmp
        self.put(self.tmp / "firmware/manifest.json", self.manifest.read_bytes())
        package = self.tmp / "package"
        for name, data in files.items():
            self.put(package / name, data)
        root = self.tmp / "root"
        self.put(root / share / "early-firmware-base.list", b"base.x\n")
        self.put(root / "usr/lib/firmware/base.x", b"base")
        required = assembler.merge_firmware(root, package)
        self.assertEqual(set(required), {f"usr/lib/firmware/{n}" for n in [*expected, "base.x"]})
        segment = package / f"usr/lib/firmware/{ERHAI}/adsp.b24"
        segment.write_bytes(MODEM.upper())
        with self.assertRaisesRegex(ValueError, "manifest differs"):
            assembler.merge_firmware(root, package)
        segment.write_bytes(MODEM)
        manifest["files"][0]["sha256"] = "0" * 64
        (package / share / "firmware-manifest.json").write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "manifest differs"):
            assembler.merge_firmware(root, package)

    def test_modem_rejects_missing_or_malformed_segments_without_fallback(self):
        image = self.modem_inputs()
        self.put(self.rom / "modem/image/adsp.b24", MODEM)
        args = ("--rom-dir", self.rom, "--modem-dir", image, "--upstream-dir", self.tmp / "mirror")
        for name, replacement, error in (
            ("adsp.b24", None, "missing adsp.b24"),
            ("cdsp.b03", b"short", "wrong size for cdsp.b03"),
            ("cdsp_dtb.b02", None, "missing cdsp_dtb.b02"),
            ("adsp_dtb.mdt", b"invalid", "ELF32"),
            ("adsp.mdt", (image / "adsp.mdt").read_bytes()[:64], "program header table"),
            ("battmgr.jsn", None, "missing battmgr.jsn"),
            ("soccp.mbn", b"", "empty modem file"),
        ):
            with self.subTest(name=name):
                path = image / name
                original = path.read_bytes()
                path.unlink()
                if replacement is not None:
                    path.write_bytes(replacement)
                self.refused(error, *args)
                path.write_bytes(original)
        (image / "adsp.b24").unlink()
        (image / "adsp.b24").symlink_to(self.rom / "modem/image/adsp.b24")
        self.refused("unsafe modem file", *args)

    def test_modem_preserves_rom_checks(self):
        image = self.modem_inputs()
        args = ("--rom-dir", self.rom, "--modem-dir", image)
        (self.rom / "vendor/firmware/dsp.x").write_bytes(VENDOR.upper())
        self.refused("SHA-256 does not match", *args)
        (self.rom / "vendor/firmware/dsp.x").write_bytes(VENDOR)
        result = self.build(*args)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_modem_distinguishes_embedded_and_external_hash_segments(self):
        image = self.modem_inputs()
        args = ("--rom-dir", self.rom, "--modem-dir", image)
        (image / "adsp.b26").unlink()
        mdt = image / "adsp.mdt"
        original = mdt.read_bytes()
        mdt.write_bytes(original[:-4])
        self.refused("missing adsp.b26", *args)
        mdt.write_bytes(original)
        (image / "adsps.jsn").unlink()
        result = self.build(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        early = self.package()[1]["usr/share/opd2413/early-firmware.list"]
        self.assertNotIn(b"adsp.b26", early)
        self.assertNotIn(b"adsps.jsn", early)
        self.assertIn(b"adsp.b24", early)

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

    def test_repeated_extra_dirs_and_same_basename(self):
        a, b = self.tmp / "a", self.tmp / "b"
        self.put(a / "nested/dsp.x", VENDOR.upper())
        self.put(a / "ath/wifi.x", MODEM)
        self.put(b / "more/dsp.x", VENDOR)
        self.put(b / "touch.x", PANEL)
        result = self.build("--extra-dir", a, "--extra-dir", b,
                            "--rocknix-dir", self.tmp / "rocknix")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.package()[1]["usr/lib/firmware/qcom/dsp.x"], VENDOR)

    def test_extra_dir_checks_size_and_digest(self):
        self.write_manifest(self.files[:1])
        for bad in (VENDOR.upper(), VENDOR + b"!"):
            self.put(self.tmp / "extra/qcom/dsp.x", bad)
            self.refused("SHA-256", "--extra-dir", self.tmp / "extra")

    def test_upstream_mirror_only_fills_missing_files(self):
        mirror = self.tmp / "mirror"
        path = mirror / "packaging/firmware/ath/board.x"
        self.put(path, WIFI.upper())
        args = ("--rom-dir", self.rom, "--fetch-upstream", "--upstream-dir", mirror)
        self.refused("SHA-256 does not match", *args)
        self.put(path, WIFI)
        result = self.build(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.package()[1]["usr/lib/firmware/ath/board.x"], WIFI)

    def test_pinned_download_verifies_before_caching_and_on_reuse(self):
        tool = support.load("pkg", BUILD.parent / "lib/local_firmware_pkg.py")
        args = mock.Mock(repo=self.tmp, upstream_dir=None)
        item = self.files[0]
        cache = self.tmp / "cache/upstream-firmware/qcom/dsp.x"
        with mock.patch.object(tool.urllib.request, "urlopen") as fetch, mock.patch.object(tool, "log"):
            fetch.return_value = io.BytesIO(VENDOR.upper())
            with self.assertRaises(tool.BuildError):
                tool.upstream_file(args, item)
            self.assertFalse(cache.exists())
            fetch.return_value = io.BytesIO(VENDOR)
            self.assertEqual(tool.upstream_file(args, item), VENDOR)
            self.assertEqual(fetch.call_args.args[0].full_url,
                             "https://raw.githubusercontent.com/yzddmr6/onepluspad-2pro-mainline/"
                             "c0285888fde6e0a6e980d8f86f8dc9eef89f9d1a/packaging/firmware/qcom/dsp.x")
            self.assertEqual(cache.read_bytes(), VENDOR)
            cache.write_bytes(VENDOR.upper())
            with self.assertRaises(tool.BuildError):
                tool.upstream_file(args, item)
            self.assertEqual(fetch.call_count, 2)

    def test_coverage_reports_partial_and_complete_without_packaging(self):
        (self.rom / "modem/image/wifi.x").unlink()
        result = self.build("--rom-dir", self.rom, "--check-coverage")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("found: 2, missing: 2", result.stdout)
        self.assertIn("missing: ath/wifi.x", result.stdout)
        self.assertIn("missing: ath/board.x", result.stdout)
        self.put(self.tmp / "extra/wifi.x", MODEM)
        result = self.build("--rom-dir", self.rom, "--extra-dir", self.tmp / "extra",
                            "--rocknix-dir", self.tmp / "rocknix", "--check-coverage")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("found: 4, missing: 0", result.stdout)
        self.assertFalse((self.tmp / "out").exists())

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
