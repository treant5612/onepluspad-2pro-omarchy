# SPDX-License-Identifier: MIT
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import support


class TempDir(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)


class UfsGuard(TempDir):
    """Runs the guard against a made-up sysfs; blockdev only records calls."""

    PARTITIONS = {
        "sda": {1: "persist", 2: "userdata", 3: "linux_rootfs", 4: "linux_data",
                5: "macos_nvram", 6: "macos_esp", 7: "macos", 8: "", 12: "linux_data2"},
        "sde": {1: "boot_a", 2: "abl_a"},
    }

    def setUp(self):
        super().setUp()
        host = self.tmp / "sys/devices/platform/soc/1d84000.ufs/host0/block"
        for disk, partitions in self.PARTITIONS.items():
            self.add(host / disk, disk)
            for number, label in partitions.items():
                self.add(host / disk / f"{disk}{number}", f"{disk}{number}", number, label)
        # A USB disk with the name of a protected partition is not our business.
        self.add(self.tmp / "sys/devices/platform/soc/usb1/block/sdz", "sdz")
        self.add(self.tmp / "sys/devices/platform/soc/usb1/block/sdz/sdz1", "sdz1", 1, "persist")
        self.log = self.tmp / "log"
        blockdev = self.tmp / "blockdev"
        blockdev.write_text(f'#!/bin/bash\necho "$2 $1" >>{self.log}\n')
        blockdev.chmod(0o755)

    def add(self, path, name, number=None, label=""):
        path.mkdir(parents=True)
        uevent = f"DEVNAME={name}\n"
        if number is not None:
            (path / "partition").write_text(f"{number}\n")
            uevent += f"PARTN={number}\n" + (f"PARTNAME={label}\n" if label else "")
        (path / "uevent").write_text(uevent)
        (path / "ro").write_text("0\n")
        links = self.tmp / "sys/class/block"
        links.mkdir(parents=True, exist_ok=True)
        (links / name).symlink_to(path)

    def guard(self, *args):
        self.log.write_text("")
        subprocess.run(
            ["bash", str(support.DEVICE / "lib/ufs-guard"), *args], check=True,
            env={**os.environ, "OPD2413_SYSFS": str(self.tmp / "sys"),
                 "OPD2413_BLOCKDEV": str(self.tmp / "blockdev"),
                 "OPD2413_RUN_DIR": str(self.tmp / "run")})
        return dict(line.removeprefix("/dev/").split() for line in self.log.read_text().splitlines())

    def test_only_owned_partitions_are_writable(self):
        rw, ro = "--setrw", "--setro"
        expected = {
            "sda": rw, "sda1": ro, "sda2": ro, "sda3": rw, "sda4": rw, "sda5": rw,
            "sda6": ro, "sda7": ro, "sda8": ro, "sda12": ro, "sde": ro, "sde1": ro, "sde2": ro,
        }
        self.assertEqual(self.guard("apply-all"), expected)

    def test_esp_opens_only_on_request(self):
        self.assertEqual(self.guard("apply", "sda6"), {"sda6": "--setro"})
        (self.tmp / "run").mkdir()
        (self.tmp / "run/esp-rw").touch()
        self.assertEqual(self.guard("apply", "sda6", "sda2"), {"sda6": "--setrw", "sda2": "--setro"})

    def test_ignores_other_and_unknown_devices(self):
        self.assertEqual(self.guard("apply", "sdz", "sdz1", "nothing"), {})


class PstoreKeep(TempDir):
    def keep(self):
        subprocess.run(["bash", str(support.DEVICE / "lib/pstore-keep"),
                        str(self.tmp / "pstore"), str(self.tmp / "archive")], check=True)

    def test_copies_records_and_keeps_twenty(self):
        (self.tmp / "pstore").mkdir()
        self.keep()
        self.assertFalse((self.tmp / "archive").exists())
        record = self.tmp / "pstore/console-ramoops-0"
        for boot in range(1, 23):
            record.write_text(f"boot {boot}\n")
            self.keep()
        names = sorted(os.listdir(self.tmp / "archive"))
        self.assertEqual(names, [f"boot-{n:06d}" for n in range(3, 23)])
        self.assertEqual((self.tmp / "archive/boot-000022" / record.name).read_text(), "boot 22\n")
        self.assertTrue(record.exists())


class InitramfsHook(TempDir):
    def build(self):
        script = f"""
            add_module() {{ echo "module $1"; }}
            add_file() {{ echo "file $2"; }}
            error() {{ printf "error $1\\n" "${{@:2}}"; }}
            source {support.DEVICE}/mkinitcpio/opd2413-firmware
            build
            echo finished
        """
        return subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                              env={**os.environ, "OPD2413_FIRMWARE_ROOT": str(self.tmp)})

    def test_adds_firmware_or_aborts(self):
        lists = self.tmp / "usr/share/opd2413"
        firmware = self.tmp / "usr/lib/firmware"
        lists.mkdir(parents=True)
        firmware.mkdir(parents=True)
        (lists / "early-firmware-base.list").write_text("# comment\nbase.mbn\n")
        (firmware / "base.mbn.zst").touch()

        result = self.build()
        self.assertEqual(result.returncode, 1)
        self.assertIn("early-firmware.list", result.stdout)

        (lists / "early-firmware.list").write_text("touch.fw\n")
        result = self.build()
        self.assertEqual(result.returncode, 1)
        self.assertIn("required firmware not found: touch.fw", result.stdout)
        self.assertNotIn("finished", result.stdout)

        (firmware / "touch.fw").touch()
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(result.stdout.splitlines(), [
            "module btrfs", "file /usr/lib/firmware/touch.fw",
            "file /usr/lib/firmware/base.mbn.zst", "finished"])

    def test_tablet_hooks_replace_desktop_hooks_idempotently(self):
        conf = support.DEVICE / "mkinitcpio/50-opd2413.conf"
        out = subprocess.run(
            ["bash", "-c", 'HOOKS=(base udev omarchy-splash microcode encrypt omarchy-restore); '
             'source "$1"; source "$1"; echo "${HOOKS[@]}"', "bash", conf],
            capture_output=True, text=True, check=True).stdout
        self.assertEqual(out.split(), ["base", "udev", "autodetect", "modconf", "kms", "keyboard",
                                       "keymap", "consolefont", "block", "filesystems", "fsck",
                                       "opd2413-firmware"])


if __name__ == "__main__":
    unittest.main()
