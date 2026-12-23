# SPDX-License-Identifier: MIT
import contextlib
import gzip
import io
import json
import lzma
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import support

stage = support.load("stage_boot", support.DEVICE / "bin/opd2413-stage-boot")
sync = support.load("rollback_sync", support.OMARCHY / "opd2413-check-rollback-sync")
CMDLINE = (support.DEVICE / "etc/cmdline.example").read_bytes()


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.boot = self.tmp / "volume/boot"
        self.boot.mkdir(parents=True)
        self.modules = self.tmp / "modules"
        self.initrd = self.tmp / "initramfs.img"
        self.cmdline = self.tmp / "cmdline"
        self.cmdline.write_bytes(CMDLINE)
        self.install()

    def install(self, release=support.RELEASE, build="#1"):
        """Replace the installed kernel, as pacman would."""
        shutil.rmtree(self.modules, ignore_errors=True)
        folder = self.modules / release
        (folder / "dtb/qcom").mkdir(parents=True)
        (folder / "pkgbase").write_text("linux-opd2413\n")
        (folder / "vmlinuz").write_bytes(support.kernel_image(release, build=build))
        (folder / "dtb/qcom/sm8750-erhai.dtb").write_bytes(support.device_tree())
        self.initrd.write_bytes(gzip.compress(support.initrd(release)))
        self.folder = folder

    def run_tool(self, *extra):
        self.out, self.err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(self.out), contextlib.redirect_stderr(self.err):
            return stage.main([
                "--boot-root", str(self.boot), "--modules-dir", str(self.modules),
                "--initrd", str(self.initrd), "--cmdline", str(self.cmdline), *extra,
            ])

    def active(self):
        return os.readlink(self.boot / "erhai")

    def meta(self):
        return json.loads((self.boot / "erhai.meta.json").read_text())

    def assert_refused(self, message, *extra):
        self.assertEqual(self.run_tool("--offline", *extra), 1)
        self.assertIn(message, self.err.getvalue())
        self.assertEqual(list(self.boot.iterdir()), [])


class Validation(Base):
    def test_rejects_gzip_kernel(self):
        path = self.folder / "vmlinuz"
        path.write_bytes(gzip.compress(path.read_bytes()))
        self.assert_refused("gzip-compressed")

    def test_rejects_invalid_images(self):
        good = support.kernel_image()
        cases = {
            "no MZ header": b"\0\0" + good[2:],
            "no ARMd magic": good[:56] + b"zimg" + good[60:],
            "no PE header": good[:64] + b"XX\0\0" + good[68:],
            "not 0xaa64": support.kernel_image(machine=0x8664),
            "no kernel release": good[:512],
        }
        for message, image in cases.items():
            with self.subTest(message):
                (self.folder / "vmlinuz").write_bytes(image)
                self.assert_refused(message)

    def test_rejects_each_missing_file(self):
        for path in (self.folder / "vmlinuz", self.folder / "dtb/qcom/sm8750-erhai.dtb",
                     self.initrd, self.cmdline):
            with self.subTest(path.name):
                data = path.read_bytes()
                path.unlink()
                self.assert_refused(f"{path} is missing")
                path.write_bytes(data)

    def test_rejects_kernel_of_another_release(self):
        (self.folder / "vmlinuz").write_bytes(support.kernel_image("7.4.0-rc1-1-opd2413"))
        self.initrd.write_bytes(support.initrd("7.4.0-rc1-1-opd2413"))
        self.assert_refused("its modules are")

    def test_rejects_stale_initramfs(self):
        self.initrd.write_bytes(gzip.compress(support.initrd("7.4.0-rc1-1-opd2413")))
        self.assert_refused("not built for kernel")

    def test_rejects_wrong_device_tree(self):
        path = self.folder / "dtb/qcom/sm8750-erhai.dtb"
        path.write_bytes(support.device_tree(b"qcom,sm8750-mtp\0"))
        self.assert_refused("not for oneplus,erhai")
        path.write_bytes(support.device_tree() + b"x")
        self.assert_refused("truncated")

    def test_rejects_bad_cmdlines(self):
        cases = {
            "single line": CMDLINE + b"quiet\n",
            "printable ASCII": "root=PARTLABEL=linux_data é\n".encode(),
            "root=PARTLABEL": CMDLINE.replace(b"linux_data", b"userdata"),
            "rootflags": CMDLINE.replace(b"subvol=@", b"subvol=@home"),
            "lacks rw": CMDLINE.replace(b" rw ", b" ro "),
        }
        for message, data in cases.items():
            with self.subTest(message):
                self.cmdline.write_bytes(data)
                self.assert_refused(message)

    def test_accepts_every_initramfs_compression(self):
        plain = support.initrd()
        early = support.cpio(["early_cpio"]) + b"\0" * 512
        images = {
            "none": plain,
            "gzip": gzip.compress(plain),
            "xz": lzma.compress(plain),
            "early+gzip": early + gzip.compress(plain),
        }
        if shutil.which("zstd"):
            images["zstd"] = subprocess.run(
                ["zstd", "-qc"], input=plain, stdout=subprocess.PIPE, check=True).stdout
        for name, image in images.items():
            with self.subTest(name):
                stage.check_initrd(image, support.RELEASE)
                with self.assertRaises(stage.StageError):
                    stage.check_initrd(image, "9.9.9")

    def test_several_kernels_need_a_choice(self):
        shutil.copytree(self.folder, self.modules / "7.3.0-1-opd2413")
        self.assert_refused("choose with --kver")
        self.assertEqual(self.run_tool("--offline", "--kver", support.RELEASE), 0)


class Publishing(Base):
    def test_flips_between_slots_and_rolls_back(self):
        self.assertEqual(self.run_tool("--offline"), 0)
        self.assertEqual(self.active(), "erhai.a")
        self.assertEqual({p.name for p in (self.boot / "erhai").iterdir()}, set(stage.FILES))
        self.assertEqual((self.boot / "erhai/cmdline").read_bytes(), CMDLINE)

        self.install("7.4.0-rc2-2-opd2413")
        self.assertEqual(self.run_tool("--offline"), 0)
        self.assertEqual(self.active(), "erhai.b")
        meta = self.meta()
        self.assertEqual((meta["active"], meta["kernel_release"]), ("erhai.b", "7.4.0-rc2-2-opd2413"))
        self.assertEqual(meta["slots"]["erhai.a"]["kernel_release"], support.RELEASE)

        self.assertEqual(self.run_tool("--offline", "--rollback"), 0)
        self.assertEqual(self.active(), "erhai.a")
        self.assertEqual(self.meta()["kernel_release"], support.RELEASE)
        self.assertIn("matching Btrfs snapshot", self.err.getvalue())
        self.assertEqual([p.name for p in self.boot.glob(".*")], [])

    def test_unchanged_files_keep_the_older_slot(self):
        self.run_tool("--offline")
        self.install("7.4.0-rc2-2-opd2413")
        self.run_tool("--offline")
        self.assertEqual(self.run_tool("--offline"), 0)
        self.assertEqual(self.active(), "erhai.b")
        self.assertEqual(self.meta()["slots"]["erhai.a"]["kernel_release"], support.RELEASE)
        self.assertEqual(self.run_tool("--offline", "--force"), 0)
        self.assertEqual(self.active(), "erhai.a")

    def test_rollback_refuses_a_damaged_slot(self):
        self.run_tool("--offline")
        self.assertEqual(self.run_tool("--offline", "--rollback"), 1)
        self.install("7.4.0-rc2-2-opd2413")
        self.run_tool("--offline")
        with open(self.boot / "erhai.a/vmlinuz", "ab") as fp:
            fp.write(b"x")
        self.assertEqual(self.run_tool("--offline", "--rollback"), 1)
        self.assertIn("differs from what was published", self.err.getvalue())
        self.assertEqual(self.active(), "erhai.b")

    def test_refuses_a_foreign_link(self):
        (self.boot / "erhai").mkdir()
        self.assertEqual(self.run_tool("--offline"), 1)
        (self.boot / "erhai").rmdir()
        os.symlink("/somewhere", self.boot / "erhai")
        self.assertEqual(self.run_tool("--offline"), 1)
        self.assertEqual(self.active(), "/somewhere")

    def test_status(self):
        self.assertEqual(self.run_tool("--status"), 1)
        self.run_tool("--offline")
        self.assertEqual(self.run_tool("--status"), 0)
        self.assertIn(f"* erhai.a  {support.RELEASE}  modules present", self.out.getvalue())
        shutil.rmtree(self.modules)
        self.assertEqual(self.run_tool("--status"), 1)


class Checkpoint(Base):
    def test_offline_never_calls_the_ioctl(self):
        with mock.patch.object(stage.fcntl, "ioctl") as ioctl:
            self.assertEqual(self.run_tool("--offline"), 0)
        ioctl.assert_not_called()

    def test_online_checkpoints_before_and_after_the_switch(self):
        links = []

        def record(fd, request, argument):
            self.assertEqual(request, 0x4004662B)
            flags = int.from_bytes(argument, "little")
            links.append((flags, os.path.lexists(self.boot / "erhai")))
            return argument

        with mock.patch.object(stage.fcntl, "ioctl", side_effect=record):
            self.assertEqual(self.run_tool(), 0)
        self.assertEqual(links, [(4, False), (0, False), (0, True)])

        # Once both slots exist, the old one is only erased after a checkpoint.
        with mock.patch.object(stage.fcntl, "ioctl", side_effect=record):
            self.run_tool("--force")
            links.clear()
            self.assertEqual(self.run_tool("--force"), 0)
        self.assertEqual([flags for flags, _ in links], [4, 0, 0, 0])

    def test_online_requires_the_checkpoint(self):
        """A temporary directory is not ext4, or we are not root: both must fail."""
        if os.geteuid() == 0:
            self.skipTest("would succeed as root on ext4")
        self.assertEqual(self.run_tool(), 1)
        self.assertIn("EXT4_IOC_CHECKPOINT failed", self.err.getvalue())
        self.assertEqual(list(self.boot.iterdir()), [])

    def test_failed_checkpoint_restores_the_previous_version(self):
        self.run_tool("--offline")
        before = (self.boot / "erhai.meta.json").read_bytes()
        self.install("7.4.0-rc2-2-opd2413")
        for failing_call in (1, 2, 3):
            with self.subTest(call=failing_call):
                calls = []

                def fail(fd, request, argument):
                    calls.append(request)
                    if len(calls) == failing_call:
                        raise OSError(5, "Input/output error")
                    return argument

                with mock.patch.object(stage.fcntl, "ioctl", side_effect=fail):
                    self.assertEqual(self.run_tool(), 1)
                self.assertEqual(len(calls), failing_call)
                self.assertEqual(self.active(), "erhai.a")
                self.assertEqual((self.boot / "erhai.meta.json").read_bytes(), before)

    def test_failed_first_publication_leaves_no_link(self):
        results = iter([None, None, OSError(5, "Input/output error")])

        def ioctl(fd, request, argument):
            result = next(results)
            if result:
                raise result

        with mock.patch.object(stage.fcntl, "ioctl", side_effect=ioctl):
            self.assertEqual(self.run_tool(), 1)
        self.assertFalse(os.path.lexists(self.boot / "erhai"))
        self.assertFalse((self.boot / "erhai.meta.json").exists())


class RollbackSync(Base):
    def check(self):
        return sync.check(self.boot, self.modules)

    def test_detects_mismatches(self):
        self.assertIn("nothing was published", self.check()[0])
        self.run_tool("--offline")
        self.assertEqual(self.check(), [])
        self.install(build="#2")
        self.assertIn("different builds", self.check()[0])
        self.install("7.4.0-rc2-2-opd2413")
        self.assertIn("the installed modules are: 7.4.0-rc2-2-opd2413", self.check()[0])
        with contextlib.redirect_stderr(io.StringIO()):
            args = ["--boot-root", str(self.boot), "--modules-dir", str(self.modules)]
            self.assertEqual(sync.main(args), 1)
            self.assertEqual(sync.main([*args, "--hook", "pre"]), 0)


if __name__ == "__main__":
    unittest.main()
