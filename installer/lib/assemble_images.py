# SPDX-License-Identifier: MIT
"""Assemble local-only UniXNU ext4 and Btrfs images from a trusted CI rootfs."""

import argparse
from contextlib import contextmanager
import hashlib
import importlib.machinery
import importlib.util
import json
import lzma
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile

REPO = Path(__file__).resolve().parents[2]
SUBVOLS = {"@home": "home", "@log": "var/log", "@pkg": "var/cache/pacman/pkg",
           "@snapshots": ".snapshots"}
IMAGES = ("linux_rootfs.img", "linux_data.img")
SHARE = "usr/share/opd2413"
FIRMWARE = "usr/lib/firmware"
PKG_METADATA = {".PKGINFO", ".BUILDINFO", ".MTREE", ".INSTALL", ".CHANGELOG"}


def load_script(name, relative):
    loader = importlib.machinery.SourceFileLoader(name, str(REPO / relative))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


boot = load_script("stage_boot", "packages/opd2413-device/src/bin/opd2413-stage-boot")
fw = load_script("firmware", "firmware/lib/local_firmware_pkg.py")
sparse = load_script("android_sparse", "installer/lib/android_sparse.py")


def image_size(value):
    if not re.fullmatch(r"[1-9]\d*[KMGT]?", value.upper()):
        raise argparse.ArgumentTypeError("expected a positive size such as 512M or 1G")
    size = value.upper()
    if size[-1].isdigit():
        return int(size)
    return int(size[:-1]) * 1024 ** ("KMGT".index(size[-1]) + 1)


def inside(root, name):
    path = root / name
    if not path.resolve().is_relative_to(root):
        raise ValueError(f"path escapes extracted root: {name}")
    return path


def extract(archive, root, keep_owner):
    if not archive.is_file():
        raise ValueError(f"missing archive: {archive}")
    with archive.open("rb") as stream:
        if stream.read(4) != b"\x28\xb5\x2f\xfd":
            raise ValueError(f"expected a zstd archive: {archive}")
    root.mkdir(parents=True)
    # GNU tar handles absolute symlinks in an Arch rootfs and restores file capabilities.
    options = (["--numeric-owner", "--same-owner", "--same-permissions", "--acls",
                "--xattrs", "--xattrs-include=*"] if keep_owner else
               ["--no-same-owner", "--no-same-permissions"])
    subprocess.run(["tar", "--zstd", *options, "-xf", archive, "-C", root], check=True)


@contextmanager
def package_stream(archive, scratch):
    if archive.suffix == ".zst":
        with tempfile.TemporaryFile(dir=scratch) as unpacked:
            subprocess.run(["zstd", "-dcq", "--", archive], stdout=unpacked, check=True)
            unpacked.seek(0)
            yield unpacked
    else:
        with archive.open("rb") as source:
            yield source


def overlay_package(root, archive):
    """Overlay trusted package files without running scripts or importing pacman metadata."""
    with package_stream(archive, root.parent) as stream, tarfile.open(fileobj=stream) as package:
        for member in package:
            name = Path(member.name)
            if name.is_absolute() or ".." in name.parts:
                raise ValueError(f"unsafe package path: {name}")
            if name.parts and name.parts[0] in PKG_METADATA:
                continue
            target = inside(root, name)
            if target != root and target.parent.resolve() != target.parent:
                raise ValueError(f"linked package parent: {name}")
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if member.issym():
                if Path(member.linkname).is_absolute():
                    raise ValueError(f"absolute package link: {name}")
                inside(root, name.parent / member.linkname)
            elif not member.isreg():
                raise ValueError(f"unsupported package entry: {name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.unlink(missing_ok=True)
            if member.issym():
                target.symlink_to(member.linkname)
            else:
                with package.extractfile(member) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)
                target.chmod(member.mode & 0o777)


def firmware_file(root, name):
    if not fw.SAFE_PATH.fullmatch(name):
        raise ValueError(f"unsafe firmware path: {name}")
    for suffix in ("", ".zst", ".xz"):
        path = inside(root, f"{FIRMWARE}/{name}{suffix}")
        if path.is_file() and path.stat().st_size:
            return path
    raise ValueError(f"missing early firmware: {name}")


def unpack_firmware(path):
    if path.suffix == ".zst":
        return subprocess.check_output(["zstd", "-dcq", path])
    if path.suffix == ".xz":
        return lzma.decompress(path.read_bytes())
    return path.read_bytes()


def merge_firmware(root, package):
    """Import only verified package payload. Never overlay pacman metadata or scripts."""
    info = inside(package, ".PKGINFO").read_text().splitlines()
    if "pkgname = opd2413-firmware" not in info:
        raise ValueError("expected an opd2413-firmware package")
    manifest = fw.load_manifest(REPO / "firmware/manifest.json")
    embedded = inside(package, f"{SHARE}/firmware-manifest.json")
    supplied = json.loads(embedded.read_bytes())
    vendor = {}
    sources = supplied.get("sources") if isinstance(supplied, dict) else None
    if isinstance(sources, dict) and fw.MODEM_SOURCE in sources:
        # Reconstruct the permitted local override without trusting package paths.
        manifest, vendor = fw.device_modem(inside(package, f"{FIRMWARE}/{fw.MODEM_DIR}"), manifest)
    if supplied != manifest:
        raise ValueError("firmware manifest differs from the repository lock")
    early = inside(package, f"{SHARE}/early-firmware.list")
    if early.read_bytes() != fw.early_list(manifest):
        raise ValueError("early-firmware.list differs from the firmware manifest")

    for item in manifest["files"]:
        name = item["install"]
        if manifest["sources"][item["source"]]["type"] == "package":
            fw.verify(item, unpack_firmware(firmware_file(root, name)))
        elif name not in vendor:
            vendor[name] = fw.read_inside(package, f"{FIRMWARE}/{name}")

    # --stock-wifi-board replaces exactly two entries with a deterministic encoding.
    board = f"{fw.WIFI}/board-2.bin"
    stock = board in vendor and fw.sha256(vendor[board]) == fw.STOCK_BOARD_SHA256
    if stock:
        expected = vendor.copy()
        fw.use_stock_board(expected, check=True)
        if expected != vendor:
            raise ValueError("stock Wi-Fi board or regulatory data mismatch")
    for item in manifest["files"]:
        name = item["install"]
        if name not in vendor:
            continue
        if not stock or name not in (board, f"{fw.WIFI}/regdb.bin"):
            fw.verify(item, vendor[name])
        target = inside(root, f"{FIRMWARE}/{name}")
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(vendor[name])
    for source in (embedded, early, inside(package, "usr/share/licenses/opd2413-firmware/LICENSE")):
        target = inside(root, source.relative_to(package))
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(source.read_bytes())

    required = {}
    for filename in ("early-firmware.list", "early-firmware-base.list"):
        entries = inside(root, f"{SHARE}/{filename}").read_text().splitlines()
        names = [line.strip() for line in entries if line.strip() and not line.startswith("#")]
        if not names:
            raise ValueError(f"empty {filename}")
        for name in names:
            path = firmware_file(root, name)
            required[str(path.relative_to(root))] = path
    return required


def kernel(root):
    modules = inside(root, "usr/lib/modules")
    releases = [p for p in modules.iterdir() if p.is_dir()]
    if len(releases) != 1:
        raise ValueError("expected exactly one installed kernel release")
    release = releases[0].name
    base = f"usr/lib/modules/{release}"
    version = boot.check_kernel(inside(root, f"{base}/vmlinuz").read_bytes())
    if version != release:
        raise ValueError(f"kernel {version} does not match modules {release}")
    boot.check_dtb(inside(root, f"{base}/dtb/qcom/sm8750-erhai.dtb").read_bytes())
    return release


def verify_initrd(path, release, required):
    """Check actual newc entries, including the contents of every early firmware file."""
    data = boot.unpack_initrd(path.read_bytes())
    missing = set(required)
    pos = 0
    modules = False
    trailer = False
    while pos < len(data):
        header = data[pos:pos + 110]
        if len(header) != 110 or header[:6] not in (b"070701", b"070702"):
            raise ValueError("invalid initrd.img cpio header")
        size, length = int(header[54:62], 16), int(header[94:102], 16)
        pos += 110
        if not length or data[pos + length - 1:pos + length] != b"\0":
            raise ValueError("invalid initrd.img cpio filename")
        name = data[pos:pos + length - 1].decode(errors="replace").removeprefix("./")
        pos = (pos + length + 3) & ~3
        if pos + size > len(data):
            raise ValueError("truncated initrd.img")
        if name in required:
            if data[pos:pos + size] != required[name].read_bytes():
                raise ValueError(f"initrd.img mismatched firmware: {name}")
            missing.discard(name)
        if (name.removeprefix("usr/") + "/").startswith(f"lib/modules/{release}/"):
            modules = True
        pos = (pos + size + 3) & ~3
        trailer = name == "TRAILER!!!"
        if trailer:
            while data[pos:pos + 1] == b"\0":
                pos += 1
    if not trailer or not modules:
        raise ValueError(f"invalid initrd.img for kernel {release}")
    if missing:
        raise ValueError(f"initrd.img missing or mismatched firmware: {sorted(missing)[0]}")


@contextmanager
def emulator(root):
    if platform.machine() in ("aarch64", "arm64"):
        yield
        return
    handler = Path("/proc/sys/fs/binfmt_misc/qemu-aarch64")
    if not handler.is_file() or not handler.read_text().startswith("enabled\n"):
        raise ValueError("register qemu-aarch64-static with binfmt_misc or use --initrd")
    # Some binfmt handlers are wrappers that exec QEMU inside the chroot, even
    # with the F flag. Newer distributions ship the static build without -static.
    binary = shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")
    if not binary:
        yield  # The persistent handler can itself be the static emulator.
        return
    dest = inside(root, f"usr/bin/{Path(binary).name}")
    with open(binary, "rb") as source, dest.open("xb") as output:
        shutil.copyfileobj(source, output)
    try:
        dest.chmod(0o755)
        yield
    finally:
        dest.unlink()


def generate_initrd(root, release):
    for name in ("dev", "proc", "sys", "boot"):
        inside(root, name).mkdir(exist_ok=True)
    path = inside(root, "boot/initramfs-linux-opd2413.img")
    path.unlink(missing_ok=True)
    # A private namespace releases all mounts even if mkinitcpio fails.
    script = """
        mount -t proc proc "$1/proc"
        mount --bind /sys "$1/sys"
        mount -t tmpfs tmpfs "$1/dev"
        ln -s /proc/self/fd "$1/dev/fd"
        ln -s /proc/self/fd/0 "$1/dev/stdin"
        ln -s /proc/self/fd/1 "$1/dev/stdout"
        ln -s /proc/self/fd/2 "$1/dev/stderr"
        for f in null zero random urandom; do
            touch "$1/dev/$f"
            mount --bind "/dev/$f" "$1/dev/$f"
        done
        # The mounted /sys describes the build host, not the tablet.
        exec chroot "$1" /usr/bin/mkinitcpio -S autodetect -k "$2" -g /boot/initramfs-linux-opd2413.img
    """
    with emulator(root):
        subprocess.run(["unshare", "--mount", "--propagation", "private", "sh", "-ec",
                        script, "mkinitcpio", root, release], check=True)
    return path


def prepare_data(root):
    marker = inside(root, "var/lib/opd2413/.resize-pending")
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch()
    for name, relative in SUBVOLS.items():
        source = inside(root, relative)
        if source.is_symlink():
            raise ValueError(f"subvolume mount point is a symlink: {relative}")
        source.mkdir(parents=True, exist_ok=True)
        source.rename(root.parent / name)
        source.mkdir()


def check_ext4(image, tree):
    with image.open("rb") as stream:
        stream.seek(0x438)
        magic, state = struct.unpack("<HH", stream.read(4))
        if magic != 0xEF53 or state != 1:
            raise ValueError("invalid or unclean ext4 superblock")

    def debugfs(request):
        return subprocess.check_output(["debugfs", "-R", request, image],
                                       stderr=subprocess.PIPE, env={**os.environ, "LC_ALL": "C"})

    if b'Fast link dest: "erhai.a"' not in debugfs("stat /boot/erhai"):
        raise ValueError("wrong /boot/erhai symlink in ext4 image")
    # debugfs does not follow fast symlinks for cat. Verify the target directly.
    for name in [f"erhai.a/{f}" for f in boot.FILES] + [boot.META]:
        if debugfs(f"cat /boot/{name}") != (tree / "boot" / name).read_bytes():
            raise ValueError(f"ext4 readback failed: /boot/{name}")


def write_sums(out, names=IMAGES):
    with (out / "SHA256SUMS").open("x", encoding="ascii", newline="\n") as sums:
        for name in names:
            digest = hashlib.sha256()
            with (out / name).open("rb") as stream:
                while block := stream.read(1024 * 1024):
                    digest.update(block)
            sums.write(f"{digest.hexdigest()}  {name}\n")


def build_images(args, work, output):
    ext, data = [output / name for name in IMAGES]
    names = list(IMAGES)
    if args.sparse:
        for size in (args.rootfs_size, args.data_size):
            sparse.block_count(size)
    tree = work / "ext4"
    rootdir = work / "data"
    commands = [
        ["mke2fs", "-q", "-t", "ext4", "-L", "linux_rootfs", "-d", tree, ext],
        ["mkfs.btrfs", "-q", "-L", "linux_data", "--rootdir", rootdir,
         *[arg for name in ("@", *SUBVOLS) for arg in ("--subvol", name)], data],
    ]
    for image, size, command in zip((ext, data), (args.rootfs_size, args.data_size), commands):
        print(f"{image.name} ({size} bytes)  {shlex.join(map(str, command))}", flush=True)
        if args.sparse:
            encoded = image.with_suffix(".sparse.img")
            print(f"Android sparse v1: {encoded.name} ({size} logical bytes)")
            names.append(encoded.name)
        if args.dry_run:
            continue
        # Never format a caller-supplied device or existing image.
        with image.open("xb") as stream:
            stream.truncate(size)
        subprocess.run(command, check=True)
        if image.stat().st_size != size:
            raise ValueError(f"unexpected size for {image.name}, choose a larger image")
        if image == ext:
            check_ext4(ext, tree)
        else:
            with data.open("rb") as stream:
                stream.seek(0x10040)
                if stream.read(8) != b"_BHRfS_M":
                    raise ValueError("invalid Btrfs superblock")
        if args.sparse:
            with image.open("rb") as source, encoded.open("xb") as dest:
                sparse.encode(source, dest, size)
    if not args.dry_run:
        write_sums(output, names)
    return names


def assemble(args, work):
    root = work / "data/@"
    package = work / "package"
    extract(args.base_rootfs, root, keep_owner=not args.dry_run)
    for archive in args.extra_pkg:
        overlay_package(root, archive)
        print(f"Overlaid {archive.name}")
    extract(args.firmware_pkg, package, keep_owner=False)
    release = kernel(root)
    required = merge_firmware(root, package)
    cmdline = inside(root, "etc/opd2413/cmdline")
    if args.cmdline is None:
        boot.check_cmdline(cmdline.read_bytes())
    else:
        # Keep future kernel updates in sync with the initial publication.
        cmdline.parent.mkdir(parents=True, exist_ok=True)
        cmdline.unlink(missing_ok=True)
        cmdline.write_bytes(boot.check_cmdline(args.cmdline.encode("ascii")))
    print(f"Verified kernel {release}, DTB, firmware manifest and {len(required)} early files")
    print("linux_rootfs: /boot/erhai -> erhai.a (vmlinuz, initrd.img, dtb, cmdline), erhai.meta.json")
    print("linux_data: @, @home, @log, @pkg, @snapshots, /var/lib/opd2413/.resize-pending")
    initrd = None
    if args.initrd is not None:
        if not args.initrd.is_file():
            raise ValueError(f"missing initrd: {args.initrd}")
        initrd = inside(root, "boot/initramfs-linux-opd2413.img")
        initrd.parent.mkdir(exist_ok=True)
        initrd.unlink(missing_ok=True)
        shutil.copyfile(args.initrd, initrd)
    else:
        print(f"chroot <rootfs> /usr/bin/mkinitcpio -S autodetect -k {release} -g /boot/initramfs-linux-opd2413.img")
        if not args.dry_run:
            initrd = generate_initrd(root, release)
    if initrd is not None:
        verify_initrd(initrd, release, required)
    if args.dry_run:
        build_images(args, work, args.out_dir)
        print("Dry run complete. No images or SHA256SUMS written.")
        return

    volume = work / "ext4/boot"
    volume.mkdir(parents=True)
    boot.stage(argparse.Namespace(boot_root=volume, modules_dir=root / "usr/lib/modules",
                                  kver=release, cmdline=cmdline, initrd=initrd,
                                  offline=True, force=False))
    prepare_data(root)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out_dir, prefix=".assemble.") as temp:
        output = Path(temp)
        names = build_images(args, work, output)
        for name in (*names, "SHA256SUMS"):
            os.replace(output / name, args.out_dir / name)
    print(f"Local only, do not share: {args.out_dir}/SHA256SUMS")


def main():
    parser = argparse.ArgumentParser(description=__doc__, prog="assemble-images.sh",
                                     epilog="Use Linux-native work storage. Real builds require "
                                     "root, e2fsprogs and mkfs.btrfs with --subvol support.")
    parser.add_argument("--base-rootfs", type=Path, required=True)
    parser.add_argument("--firmware-pkg", type=Path, required=True)
    parser.add_argument("--extra-pkg", type=Path, action="append", default=[], metavar="PATH",
                        help="overlay a trusted local package before initramfs generation (repeatable)")
    parser.add_argument("--out-dir", type=Path, default=REPO / "out/images")
    parser.add_argument("--work", type=Path, default=REPO / "work",
                        help="Linux-native scratch directory (especially on WSL2)")
    parser.add_argument("--rootfs-size", type=image_size, default="1G", help="ext4 size (default 1G)")
    parser.add_argument("--data-size", type=image_size, default="8G", help="Btrfs size (default 8G)")
    parser.add_argument("--initrd", type=Path)
    parser.add_argument("--sparse", action="store_true",
                        help="also emit Android sparse v1 *.sparse.img files for Windows fastboot")
    parser.add_argument("--cmdline")
    parser.add_argument("--dry-run", action="store_true",
                        help="extract and verify inputs without chroot or filesystem tools")
    args = parser.parse_args()
    try:
        if not args.dry_run and os.geteuid() != 0:
            raise ValueError("root is needed to preserve rootfs ownership (or use --dry-run)")
        args.work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="assemble.", dir=args.work.resolve()) as temp:
            if not args.dry_run and (os.stat(temp).st_uid != 0 or os.stat(temp).st_mode & 0o077):
                raise ValueError("use --work on a Linux filesystem that preserves ownership and modes")
            assemble(args, Path(temp))
    except (OSError, ValueError, KeyError, OverflowError, lzma.LZMAError, subprocess.CalledProcessError,
            tarfile.TarError, fw.BuildError, boot.StageError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
