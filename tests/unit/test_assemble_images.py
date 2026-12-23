# SPDX-License-Identifier: MIT
"""Offline tests for the local image assembler. All firmware is synthetic."""

import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import support

assembler = support.load("assemble_images", support.REPO / "installer/lib/assemble_images.py")
VENDOR = b"synthetic vendor data"
BASE = b"synthetic distribution data"
CMDLINE = "root=PARTLABEL=linux_data rootflags=subvol=@ rw"
MODULES = f"usr/lib/modules/{support.RELEASE}"
SHARE = "usr/share/opd2413"
FW = "usr/lib/firmware"


def archive(path, files):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as tar:
        for name, data in files.items():
            item = tarfile.TarInfo(name)
            item.size = len(data)
            tar.addfile(item, io.BytesIO(data))
    path.write_bytes(subprocess.check_output(["zstd", "-qc"], input=stream.getvalue()))


def initrd(files):
    data = bytearray()
    for name, content in [*files.items(), ("TRAILER!!!", b"")]:
        raw = name.encode() + b"\0"
        fields = [0, 0o100644, 0, 0, 1, 0, len(content), 0, 0, 0, 0, len(raw), 0]
        data += b"070701" + b"".join(b"%08x" % f for f in fields) + raw
        data += b"\0" * (-len(data) % 4)
        data += content
        data += b"\0" * (-len(data) % 4)
    return data


class AssembleImages(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # Exercise the real CLI against a synthetic repository lock. The CLI never
        # accepts a replacement manifest from the package or command line.
        for name in ("installer/assemble-images.sh", "installer/lib/assemble_images.py",
                     "installer/lib/android_sparse.py",
                     "packages/opd2413-device/src/bin/opd2413-stage-boot",
                     "firmware/lib/local_firmware_pkg.py"):
            target = self.tmp / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(support.REPO / name, target)
        manifest = {"schema_version": 1, "device": {"model": "OPD2413"},
                    "sources": {"stock": {"type": "stock-ota"}, "base": {"type": "package"}},
                    "files": [
                        {"source": source, "install": name, "source_path": name, "initramfs": True,
                         "size": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}
                        for source, name, blob in (("stock", "vendor.x", VENDOR),
                                                   ("base", "base.x", BASE))]}
        lock = json.dumps(manifest).encode()
        (self.tmp / "firmware/manifest.json").write_bytes(lock)
        self.base = {
            f"{MODULES}/vmlinuz": support.kernel_image(),
            f"{MODULES}/dtb/qcom/sm8750-erhai.dtb": support.device_tree(),
            f"{SHARE}/early-firmware-base.list": b"# base\nbase.x\ntopology.x\n",
            f"{FW}/base.x": BASE,
            f"{FW}/topology.x": b"audio",
            "etc/opd2413/cmdline": CMDLINE.encode(),
            "home/test-file": b"user",
            "var/log/test-file": b"log",
            "var/cache/pacman/pkg/test-file": b"cache",
            ".snapshots/test-file": b"snapshots",
        }
        self.package = {
            ".PKGINFO": b"pkgname = opd2413-firmware\n",
            f"{SHARE}/firmware-manifest.json": lock,
            f"{SHARE}/early-firmware.list": assembler.fw.early_list(manifest),
            f"{FW}/vendor.x": VENDOR,
            "usr/share/licenses/opd2413-firmware/LICENSE": b"synthetic",
        }
        self.ram = {f"{MODULES}/modules.dep": b"", f"{FW}/vendor.x": VENDOR,
                    f"{FW}/base.x": BASE, f"{FW}/topology.x": b"audio"}
        self.image = self.tmp / "initrd"
        self.out = self.tmp / "out/images"

    def inputs(self):
        base = self.tmp / "base.tar.zst"
        package = self.tmp / "opd2413-firmware-test.pkg.tar.zst"
        archive(base, self.base)
        archive(package, self.package)
        self.image.write_bytes(initrd(self.ram))
        return [self.tmp / "installer/assemble-images.sh", "--base-rootfs", base,
                "--firmware-pkg", package]

    def preview(self, *args, failure=None):
        result = subprocess.run([*self.inputs(), "--dry-run", *args], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1 if failure else 0, result.stderr)
        if failure:
            self.assertIn(failure, result.stderr)
        self.assertFalse(self.out.exists())
        self.assertEqual(list((self.tmp / "work").iterdir()), [])
        return result.stdout

    def test_dry_run_with_and_without_override(self):
        plan = self.preview()
        for text in ("mkinitcpio", "mke2fs", "mkfs.btrfs", "erhai -> erhai.a",
                     "--subvol @home", "--subvol @log", "--subvol @pkg", "--subvol @snapshots",
                     "1073741824 bytes", "8589934592 bytes", ".resize-pending"):
            self.assertIn(text, plan)
        del self.base["etc/opd2413/cmdline"]
        plan = self.preview("--initrd", self.image, "--cmdline", CMDLINE, "--rootfs-size", "256M")
        self.assertNotIn("mkinitcpio", plan)
        self.assertIn("268435456 bytes", plan)

    def test_offline_mkinitcpio_skips_autodetect(self):
        command = '/usr/bin/mkinitcpio -S autodetect -k {} -g /boot/initramfs-linux-opd2413.img'
        self.assertIn(command.format(support.RELEASE), self.preview())
        with patch.object(assembler, "emulator"), patch.object(assembler.subprocess, "run") as run:
            assembler.generate_initrd(self.tmp, support.RELEASE)
        args = run.call_args.args[0]
        script = args[args.index("-ec") + 1]
        self.assertIn(command.format('"$2"'), script)

    def test_dry_run_overlays_extra_packages_in_order_before_verification(self):
        device = self.tmp / "opd2413-device.pkg.tar.zst"
        omarchy = self.tmp / "opd2413-omarchy.pkg.tar.zst"
        listing = f"{SHARE}/early-firmware-base.list"
        archive(device, {listing: self.base.pop(listing), "etc/opd2413/cmdline": b"invalid"})
        archive(omarchy, {"etc/opd2413/cmdline": CMDLINE.encode()})
        plan = self.preview("--extra-pkg", device, "--extra-pkg", omarchy)
        self.assertIn("mkinitcpio", plan)
        self.preview("--extra-pkg", omarchy, "--extra-pkg", device, failure="linux_data")

    def test_overlay_replaces_tablet_config_and_ignores_metadata(self):
        root = self.tmp / "root"
        dropins = root / "etc/mkinitcpio.conf.d"
        dropins.mkdir(parents=True)
        (dropins / "00-omarchy-hooks.conf").write_text("HOOKS=(base omarchy-splash microcode encrypt)\n")
        tablet = dropins / "50-opd2413.conf"
        tablet.write_text("HOOKS+=(opd2413-firmware)\n")
        metadata = (".PKGINFO", ".BUILDINFO", ".MTREE", ".INSTALL", ".CHANGELOG")
        files = {f"./{name}": b"ignored" for name in metadata}
        files[str(tablet.relative_to(root))] = (support.DEVICE / "mkinitcpio/50-opd2413.conf").read_bytes()
        device = self.tmp / "opd2413-device.pkg.tar.zst"
        archive(device, files)
        assembler.overlay_package(root, device)
        for name in metadata:
            self.assertFalse((root / name).exists())
        hooks = subprocess.check_output(
            ["bash", "-ec", 'for conf in *.conf; do source "$conf"; done; echo "${HOOKS[@]}"'],
            cwd=dropins, text=True).split()
        self.assertIn("opd2413-firmware", hooks)
        self.assertFalse({"encrypt", "omarchy-splash", "microcode"}.intersection(hooks))

    def test_overlay_preserves_executables_and_relative_links(self):
        root = self.tmp / "root"
        root.mkdir()
        device = self.tmp / "opd2413-device.pkg.tar.xz"
        with tarfile.open(device, "w:xz") as package:
            helper = tarfile.TarInfo("usr/bin/helper")
            helper.mode = 0o755
            package.addfile(helper)
            link = tarfile.TarInfo("usr/lib/helper")
            link.type = tarfile.SYMTYPE
            link.linkname = "../bin/helper"
            package.addfile(link)
        assembler.overlay_package(root, device)
        self.assertEqual((root / "usr/lib/helper").readlink(), Path("../bin/helper"))
        self.assertEqual((root / "usr/bin/helper").stat().st_mode & 0o777, 0o755)

    def test_overlay_rejects_paths_outside_root(self):
        root = self.tmp / "root"
        root.mkdir()
        (root / "linked").symlink_to("..")
        device = self.tmp / "opd2413-device.pkg.tar.zst"
        for name in ("../outside", str(self.tmp / "outside"), "linked/outside"):
            archive(device, {name: b"bad"})
            with self.assertRaises(ValueError):
                assembler.overlay_package(root, device)
            self.assertFalse((self.tmp / "outside").exists())
        self.preview("--extra-pkg", self.tmp / "missing.pkg.tar.zst", failure="missing.pkg.tar.zst")

    def test_refuses_missing_early_firmware_and_lists(self):
        del self.base[f"{FW}/topology.x"]
        self.preview(failure="missing early firmware: topology.x")
        del self.base[f"{SHARE}/early-firmware-base.list"]
        self.preview(failure="early-firmware-base.list")
        del self.package[f"{FW}/vendor.x"]
        self.preview(failure="vendor.x")

    def test_rejects_forged_manifest_or_payload(self):
        self.package[f"{FW}/vendor.x"] = VENDOR.upper()
        self.preview(failure="SHA-256")
        self.package[f"{SHARE}/firmware-manifest.json"] = b"{}"
        self.preview(failure="manifest differs")

    def test_checks_release_and_efi_stub(self):
        for image, reason in ((support.kernel_image(machine=0x8664), "0xaa64"),
                              (support.kernel_image("6.1-other"), "does not match"),
                              (b"not a kernel", "MZ")):
            self.base[f"{MODULES}/vmlinuz"] = image
            self.preview(failure=reason)
        self.base["usr/lib/modules/second/vmlinuz"] = support.kernel_image()
        self.preview(failure="exactly one")

    def test_checks_initrd_contents_and_cmdline(self):
        self.ram[f"{FW}/vendor.x"] = b"wrong"
        self.preview("--initrd", self.image, failure="mismatched firmware")
        self.preview("--cmdline", CMDLINE + "\nother", failure="single line")

    def test_rejects_wrong_dtb_and_traversal_in_base_list(self):
        self.base[f"{SHARE}/early-firmware-base.list"] = b"../outside\n"
        self.preview(failure="unsafe firmware path")
        self.base[f"{MODULES}/dtb/qcom/sm8750-erhai.dtb"] = support.device_tree(b"wrong" * 5)
        self.preview(failure="not for oneplus,erhai")

    def test_rejects_bad_archives_without_output(self):
        for index in (2, 4):
            cmd = self.inputs()
            cmd[index].write_bytes(b"not an archive")
            result = subprocess.run([*cmd, "--dry-run"], capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn("expected a zstd archive", result.stderr)
            self.assertFalse(self.out.exists())
            self.assertEqual(list((self.tmp / "work").iterdir()), [])

    def test_split_subvolumes_preserves_contents(self):
        root = self.tmp / "data/@"
        for name, data in self.base.items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        assembler.prepare_data(root)
        self.assertTrue((root / "var/lib/opd2413/.resize-pending").is_file())
        for name, rel in assembler.SUBVOLS.items():
            self.assertEqual(list((root / rel).iterdir()), [])
            self.assertEqual((root.parent / name / "test-file").read_bytes(),
                             self.base[f"{rel}/test-file"])

    def test_checksums_match_windows_reader(self):
        script = (support.REPO / "installer/host-win/flash-linux-partitions.ps1").read_text()
        pattern = re.search(r"\$line -notmatch '([^']+)'", script).group(1)
        for name in ("linux_rootfs.img", "linux_data.img"):
            (self.tmp / name).write_bytes(name.encode())
        assembler.write_sums(self.tmp)
        lines = (self.tmp / "SHA256SUMS").read_text().splitlines()
        self.assertEqual(len(lines), 2)
        for line, name in zip(lines, ("linux_rootfs.img", "linux_data.img")):
            match = re.fullmatch(pattern, line)
            self.assertIsNotNone(match)
            self.assertEqual(match.groups(), (hashlib.sha256(name.encode()).hexdigest(), name))

    def test_sparse_preview_and_checksums(self):
        plan = self.preview("--sparse", "--data-size", "16G")
        self.assertIn("linux_data.sparse.img (17179869184 logical bytes)", plan)
        self.assertIn("linux_rootfs.sparse.img", plan)
        self.preview("--sparse", "--data-size", "4097", failure="4096-byte")

        def format_image(command, check):
            if command[0] == "mkfs.btrfs":
                with command[-1].open("r+b") as image:
                    image.seek(0x10040)
                    image.write(b"_BHRfS_M")

        args = SimpleNamespace(sparse=True, rootfs_size=4096, data_size=131072, dry_run=False)
        with patch.object(assembler.subprocess, "run", format_image), patch.object(assembler, "check_ext4"):
            names = assembler.build_images(args, self.tmp, self.tmp)
        self.assertEqual(names, ["linux_rootfs.img", "linux_data.img",
                                 "linux_rootfs.sparse.img", "linux_data.sparse.img"])
        expected = "".join(f"{hashlib.sha256((self.tmp / name).read_bytes()).hexdigest()}  {name}\n"
                           for name in names)
        self.assertEqual((self.tmp / "SHA256SUMS").read_bytes(), expected.encode())


if __name__ == "__main__":
    unittest.main()
