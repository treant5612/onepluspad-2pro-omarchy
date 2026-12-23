# SPDX-License-Identifier: MIT
"""Collect, verify and package firmware locally.

Started by build-local-firmware-pkg.sh, which documents the options.
"""

import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

FAT_PARTITIONS = {"modem", "bluetooth"}
EROFS_PARTITIONS = {"vendor", "odm"}
# Read from a running tablet as files; the others are dumped as a whole.
MOUNTED_PARTITIONS = {"vendor": "/vendor", "odm": "/odm"}
UPSTREAM = (
    "https://raw.githubusercontent.com/yzddmr6/onepluspad-2pro-mainline/"
    "c0285888fde6e0a6e980d8f86f8dc9eef89f9d1a/packaging/firmware/"
)

WIFI = "ath12k/WCN7860/hw2.0"
# ath12k-bdencoder (qca-swiss-army-knife 6df4dae3) produces the same bytes.
STOCK_BOARD_SHA256 = "ebccfeb4eead62c8d408c2de58fa7f107486bcd5375bb277431e1841b7097a40"
BOARD_NAMES = (
    "bus=pci,vendor=17cb,device=110e,subsystem-vendor=17cb,subsystem-device=110e,"
    "qmi-chip-id=2,qmi-board-id=255",
    "bus=pci,qmi-chip-id=0,qmi-board-id=255",
)

LICENSE_TEXT = """\
The firmware in this package belongs to Qualcomm, OnePlus/OPLUS, Novatek, Awinic
and other vendors. It was collected on your own computer from sources you are
entitled to use. No license to redistribute it is granted: do not publish or
share this package, or an initramfs or disk image that contains it.

Sources and hashes: /usr/share/opd2413/firmware-manifest.json
"""


class BuildError(Exception):
    """The inputs are incomplete or do not match the manifest."""


def log(message: str) -> None:
    print(f"==> {message}", flush=True)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def need_tool(name: str, package: str) -> str:
    path = shutil.which(name)
    if not path:
        raise BuildError(f"{name} is required (package {package})")
    return path


def run(argv: list[str]) -> None:
    result = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        text = result.stdout.decode(errors="replace").strip()
        raise BuildError(f"{Path(argv[0]).name} failed: {text[-800:]}")


# --- Manifest ---------------------------------------------------------------

SAFE_PATH = re.compile(r"(?!\.{1,2}(/|$))[A-Za-z0-9._@+-]+(/(?!\.{1,2}(/|$))[A-Za-z0-9._@+-]+)*")


def load_manifest(path: Path) -> dict:
    """The parts of manifest.schema.json this tool relies on. CI checks the rest."""
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 1 or manifest["device"]["model"] != "OPD2413":
        raise BuildError(f"{path} is not an OPD2413 firmware manifest")
    seen = set()
    for item in manifest["files"]:
        for key in ("install", "source_path"):
            if not SAFE_PATH.fullmatch(item[key]):
                raise BuildError(f"unsafe path in the manifest: {item[key]!r}")
        if item["install"] in seen:
            raise BuildError(f"listed twice: {item['install']}")
        seen.add(item["install"])
        if item["source"] not in manifest["sources"]:
            raise BuildError(f"unknown source {item['source']!r}")
    return manifest


def verify(item: dict, data: bytes) -> bytes:
    if len(data) != item["size"]:
        raise BuildError(
            f"{item['install']}: size is {len(data)}, the manifest says {item['size']} "
            "(another ROM version?)"
        )
    if sha256(data) != item["sha256"]:
        raise BuildError(f"{item['install']}: SHA-256 does not match (another ROM version?)")
    return data


# --- Reading images ---------------------------------------------------------


def dtbo_properties(image: bytes, wanted: str) -> list[bytes]:
    """All values of NODE/PROPERTY in the overlays of an Android DTBO image."""
    node, _, prop = wanted.rpartition("/")
    if len(image) < 32 or image[:4] != b"\xd7\xb7\xab\x1e":
        raise BuildError("dtbo.img is not a DTBO image")
    entry_size, count, offset = struct.unpack_from(">3I", image, 12)
    if entry_size < 8:
        raise BuildError("dtbo.img has a damaged header")
    found = []
    try:
        for index in range(count):
            size, start = struct.unpack_from(">2I", image, offset + index * entry_size)
            found += _fdt_properties(image[start : start + size], node, prop)
    except (struct.error, IndexError, ValueError) as exc:
        raise BuildError(f"dtbo.img is damaged: {exc}") from exc
    return found


def _fdt_properties(blob: bytes, node: str, prop: str) -> list[bytes]:
    if blob[:4] != b"\xd0\x0d\xfe\xed":
        raise BuildError("dtbo.img holds an entry that is not a device tree")
    pos, strings = struct.unpack_from(">2I", blob, 8)
    path: list[str] = []
    found = []
    while True:
        token = struct.unpack_from(">I", blob, pos)[0]
        pos += 4
        if token == 1:  # FDT_BEGIN_NODE
            end = blob.index(b"\0", pos)
            path.append(blob[pos:end].decode("ascii", "replace"))
            pos = (end + 4) & ~3
        elif token == 2:  # FDT_END_NODE
            path.pop()
        elif token == 3:  # FDT_PROP
            size, name_offset = struct.unpack_from(">2I", blob, pos)
            pos += 8
            if path and path[-1] == node:
                start = strings + name_offset
                name = blob[start : blob.index(b"\0", start)].decode("ascii", "replace")
                if name == prop:
                    found.append(blob[pos : pos + size])
            pos = (pos + size + 3) & ~3
        elif token == 9:  # FDT_END
            return found
        elif token != 4:  # FDT_NOP
            raise BuildError("dtbo.img holds a damaged device tree")


def read_inside(root: Path, relative: str) -> bytes:
    """Read a file from an unpacked image without following links out of it."""
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise BuildError(f"{relative} points outside {root}")
    if not path.is_file():
        raise BuildError(f"{relative} not found in {root}")
    return path.read_bytes()


def read_available(root: Path, members: list[str]) -> dict[str, bytes]:
    return {m: read_inside(root, m) for m in members if os.path.lexists(root / m)}


# --- Device-matched split DSP images -----------------------------------------

MODEM_DIR = "qcom/sm8750/erhai"
MODEM_SOURCE = "device-modem"
DSP_IMAGES = ("adsp", "adsp_dtb", "cdsp", "cdsp_dtb")
MODEM_FILES = {"adspr.jsn", "adsps.jsn", "adspua.jsn", "battmgr.jsn", "cdspr.jsn", "soccp.mbn"}
DSP_FILE = re.compile(r"[ac]dsp(?:_dtb)?\.(?:mdt|b[0-9]{2})")


def modem_filename(name: str) -> bool:
    return name in MODEM_FILES or DSP_FILE.fullmatch(name) is not None


def validate_mdt(stem: str, files: dict[str, bytes]) -> None:
    """Check split ELF32 segments by program-header index, including numbering gaps."""
    name = f"{stem}.mdt"
    data = files.get(name)
    if not data:
        raise BuildError(f"missing {name}")
    if len(data) < 52 or data[:6] != b"\x7fELF\x01\x01":
        raise BuildError(f"{name}: expected little-endian ELF32")
    offset, = struct.unpack_from("<I", data, 28)
    stride, count = struct.unpack_from("<HH", data, 42)
    if offset < 52 or stride != 32 or not 0 < count <= 100 or offset + stride * count > len(data):
        raise BuildError(f"{name}: invalid ELF program header table")
    header_size, = struct.unpack_from("<I", data, offset + 16)  # first p_filesz
    loaded = False
    for index in range(count):
        kind, start, _, _, size, memsize, flags, _ = struct.unpack_from("<8I", data, offset + stride * index)
        segment = f"{stem}.b{index:02d}"
        # The Qualcomm loader skips BSS and non-loadable headers. A hash may
        # already be packed after the ELF header in the MDT.
        is_hash = (flags & 0x07000000) == 0x02000000
        if is_hash:
            required = start + size > len(data) and header_size + size != len(data)
        elif kind == 1 and size:  # PT_LOAD with file data
            if size > memsize:
                raise BuildError(f"{name}: {segment} exceeds its memory size")
            loaded = True
            required = True
        else:
            required = False
        if required and segment not in files:
            raise BuildError(f"{name}: missing {segment}")
        if segment in files and len(files[segment]) != size:
            raise BuildError(f"{name}: wrong size for {segment}, expected {size}")
    if not loaded:
        raise BuildError(f"{name}: no file-backed loadable segments")
    for segment in files:
        if segment.startswith(f"{stem}.b") and int(segment[-2:]) >= count:
            raise BuildError(f"{name}: unexpected {segment}")


def device_modem(directory: Path, manifest: dict) -> tuple[dict, dict[str, bytes]]:
    """Rebuild only the allowlisted modem entries from one local image directory."""
    files = {}
    for path in directory.iterdir():
        name = path.name.lower()
        if not modem_filename(name):
            continue
        if name in files or path.is_symlink() or not path.is_file():
            raise BuildError(f"ambiguous or unsafe modem file: {name}")
        files[name] = read_inside(directory, path.name)
        if not files[name]:
            raise BuildError(f"empty modem file: {name}")
    for stem in DSP_IMAGES:
        validate_mdt(stem, files)
    for name in ("soccp.mbn", "battmgr.jsn"):
        if name not in files:
            raise BuildError(f"missing {name}")

    sources = {**manifest["sources"], MODEM_SOURCE: {"type": "device-partition", "version": "modem_a"}}
    items = []
    for item in manifest["files"]:
        folder, _, name = item["install"].rpartition("/")
        if item.get("source_partition") == "modem" and folder == MODEM_DIR and modem_filename(name):
            continue
        items.append(item)
    payload = {}
    for name, data in sorted(files.items()):
        install = f"{MODEM_DIR}/{name}"
        category = "cdsp" if name.startswith("cdsp") else "adsp"
        if name == "soccp.mbn":
            category = "soccp"
        items.append({"install": install, "category": category, "source": MODEM_SOURCE,
                      "source_partition": "modem", "source_path": f"image/{name}",
                      "size": len(data), "sha256": sha256(data), "initramfs": True,
                      "license": "LicenseRef-Proprietary"})
        payload[install] = data
    return {**manifest, "sources": sources, "files": items}, payload


def unpack(partition: str, image: Path, dest: Path, members: list[str]) -> None:
    with open(image, "rb") as fp:
        if fp.read(4) == b"\x3a\xff\x26\xed":
            raise BuildError(f"{image.name} is a sparse image; convert it with simg2img first")
    dest.mkdir(parents=True)
    if partition in FAT_PARTITIONS:
        mcopy = need_tool("mcopy", "mtools")
        folders: dict[str, list[str]] = {}
        for member in members:
            folders.setdefault(os.path.dirname(member), []).append(member)
        for folder, names in folders.items():
            (dest / folder).mkdir(parents=True, exist_ok=True)
            run([mcopy, "-n", "-i", str(image), *[f"::/{n}" for n in names], str(dest / folder)])
    else:
        fsck = need_tool("fsck.erofs", "erofs-utils")
        log(f"unpacking {image.name}")
        run([fsck, f"--extract={dest}", "--no-preserve", "--overwrite", str(image)])


class RomDir:
    """An unpacked ROM: NAME.img files or NAME/ directories."""

    def __init__(self, root: Path, work: Path):
        if not root.is_dir():
            raise BuildError(f"{root} is not a directory")
        self.root = root
        self.work = work

    def image(self, partition: str) -> Path | None:
        for name in (f"{partition}.img", f"{partition}_a.img"):
            if (self.root / name).is_file():
                return self.root / name
        return None

    def fetch(self, partition: str, items: list[dict]) -> dict[str, bytes]:
        members = [item["source_path"] for item in items]
        folder = self.root / partition
        image = self.image(partition)
        if partition == "dtbo" and image:
            return dtbo_files(image.read_bytes(), items)
        if folder.is_dir():
            return read_available(folder, members)
        if not image:
            return {}
        dest = self.work / partition
        unpack(partition, image, dest, members)
        try:
            return read_available(dest, members)
        finally:
            shutil.rmtree(dest, ignore_errors=True)


class Adb:
    """A rooted tablet running ColorOS. Runs only getprop, id and cat."""

    def __init__(self, work: Path):
        self.adb = need_tool("adb", "android-tools")
        self.work = work
        model = self.prop("ro.product.model")
        if model != "OPD2413":
            raise BuildError(f"the connected device is {model or 'unknown'}, not OPD2413")
        self.slot = self.prop("ro.boot.slot_suffix")
        if self.slot not in ("_a", "_b"):
            raise BuildError("the active slot is unknown")
        if b"uid=0" not in self.root("id"):
            raise BuildError("root is not available: allow it for the shell and try again")

    def _output(self, *argv: str) -> bytes:
        result = subprocess.run([self.adb, *argv], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.returncode:
            raise BuildError(f"adb failed: {result.stderr.decode(errors='replace').strip()}")
        return result.stdout

    def prop(self, name: str) -> str:
        return self._output("shell", "getprop", name).decode(errors="replace").strip()

    def root(self, command: str) -> bytes:
        return self._output("exec-out", f"su -c '{command}'")

    def cat(self, path: str) -> bytes:
        if not re.fullmatch(r"/[A-Za-z0-9._/@+-]+", path):
            raise BuildError(f"unsafe path: {path!r}")
        return self.root(f"cat {path}")

    def fetch(self, partition: str, items: list[dict]) -> dict[str, bytes]:
        if partition in MOUNTED_PARTITIONS:
            base = MOUNTED_PARTITIONS[partition]
            return {i["source_path"]: self.cat(f"{base}/{i['source_path']}") for i in items}
        log(f"reading {partition}{self.slot} from the tablet")
        data = self.cat(f"/dev/block/by-name/{partition}{self.slot}")
        if partition == "dtbo":
            return dtbo_files(data, items)
        image = self.work / f"{partition}.img"
        image.write_bytes(data)
        dest = self.work / partition
        try:
            unpack(partition, image, dest, [i["source_path"] for i in items])
            return {i["source_path"]: read_inside(dest, i["source_path"]) for i in items}
        finally:
            image.unlink()
            shutil.rmtree(dest, ignore_errors=True)


def dtbo_files(image: bytes, items: list[dict]) -> dict[str, bytes]:
    files = {}
    for item in items:
        values = dtbo_properties(image, item["source_path"])
        if not values:
            continue
        # Overlays for other panels may carry other versions of the property.
        files[item["source_path"]] = next(
            (v for v in values if sha256(v) == item["sha256"]), values[0]
        )
    return files


# --- Wi-Fi ------------------------------------------------------------------


def fetch_rocknix(source: dict, item: dict) -> bytes:
    match = re.fullmatch(r"https://github\.com/([\w.-]+/[\w.-]+)", source["url"])
    if not match:
        raise BuildError(f"unsupported source address: {source['url']}")
    url = (
        f"https://raw.githubusercontent.com/{match.group(1)}/{source['version']}/"
        f"{item['source_path']}"
    )
    return download(url, item)


def download(url: str, item: dict) -> bytes:
    log(f"downloading {item['install']}")
    request = urllib.request.Request(url, headers={"User-Agent": "python-urllib"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read(item["size"] + 1)
    except OSError as exc:
        raise BuildError(f"download failed: {url}: {exc}") from exc


def upstream_file(args: argparse.Namespace, item: dict) -> bytes:
    name = item["install"]
    if args.upstream_dir:
        mirror = args.upstream_dir
        if (mirror / "packaging/firmware").is_dir():
            mirror = mirror / "packaging/firmware"
        return verify(item, read_inside(mirror, name))

    cache = args.repo / "cache/upstream-firmware"
    path = cache / name
    if not path.resolve().is_relative_to(args.repo.resolve() / "cache/upstream-firmware"):
        raise BuildError(f"unsafe cache path for {name}")
    if path.is_file():
        return verify(item, read_inside(cache, name))
    data = verify(item, download(UPSTREAM + name, item))
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        part = Path(tmp) / "download"
        part.write_bytes(data)
        os.replace(part, path)
    return data


def extra_files(roots: list[Path], items: list[dict]) -> dict[str, bytes]:
    """A basename only narrows the search. Different regdb.bin files coexist."""
    wanted = {}
    for item in items:
        for name in {Path(item[k]).name for k in ("install", "source_path")}:
            wanted.setdefault(name, []).append(item)
    files = {}
    for root in roots:
        if not root.is_dir():
            raise BuildError(f"{root} is not a directory")
        for folder, _, names in os.walk(root):
            for name in wanted.keys() & set(names):
                path = Path(folder) / name
                if path.is_symlink() or not path.is_file():
                    continue
                for item in wanted[name]:
                    key = item["install"]
                    if key in files or path.stat().st_size != item["size"]:
                        continue
                    with path.open("rb") as fp:
                        data = fp.read(item["size"] + 1)
                    if len(data) == item["size"] and sha256(data) == item["sha256"]:
                        files[key] = data
    return files


def pack_board(board: bytes, regdb: bytes) -> bytes:
    """Wrap board data and regulatory database in ath12k's board-2.bin format.

    A magic string, then elements of (id, length, data). Element 0 holds board
    data and element 1 the regulatory database; inside, 0 is a name and 1 the
    data. Everything is padded to four bytes.
    """

    def pad(data: bytes) -> bytes:
        return data + b"\x6d" * (-len(data) % 4)

    def element(kind: int, data: bytes) -> bytes:
        return struct.pack("<2I", kind, len(data)) + pad(data)

    out = pad(b"QCA-ATH12K-BOARD\0")
    for kind, data in ((0, board), (1, regdb)):
        names = b"".join(element(0, name.encode()) for name in BOARD_NAMES)
        out += element(kind, names + element(1, data))
    return out


def use_stock_board(files: dict[str, bytes], check: bool) -> None:
    board = files[f"{WIFI}/erhai/bdwlan.elf"]
    regdb = files[f"{WIFI}/erhai/regdb.bin"]
    packed = pack_board(board, regdb)
    if check and sha256(packed) != STOCK_BOARD_SHA256:
        raise BuildError("the packed board-2.bin differs from the reference encoder's")
    files[f"{WIFI}/board-2.bin"] = packed
    files[f"{WIFI}/regdb.bin"] = regdb


# --- Package ----------------------------------------------------------------


def package_version(manifest: dict) -> str:
    """OPD2413_11.C.34_1340_202607031844 -> 11.C.34.1340"""
    versions = {s["version"] for s in manifest["sources"].values() if s["type"] == "stock-ota"}
    if len(versions) != 1:
        raise BuildError("the manifest must refer to exactly one ROM version")
    version = versions.pop()
    match = re.fullmatch(r"OPD2413_([A-Za-z0-9.]+)_(\d+)_\d+", version)
    if not match:
        raise BuildError(f"unexpected ROM version {version!r}")
    return f"{match.group(1)}.{match.group(2)}"


def early_list(manifest: dict) -> bytes:
    lines = ["# Firmware for the initramfs, relative to /usr/lib/firmware."]
    lines += sorted(item["install"] for item in manifest["files"] if item["initramfs"])
    return ("\n".join(lines) + "\n").encode()


def write_package(path: Path, version: str, content: dict[str, bytes]) -> None:
    """Write a pacman package: .PKGINFO and .MTREE first, then the files."""
    now = int(os.environ.get("SOURCE_DATE_EPOCH", time.time()))
    folders = sorted({str(p) for name in content for p in Path(name).parents if str(p) != "."})

    info = {
        "pkgname": "opd2413-firmware",
        "pkgbase": "opd2413-firmware",
        "pkgver": f"{version}-1",
        "pkgdesc": "Locally collected firmware for the OnePlus Pad 2 Pro (do not redistribute)",
        "url": "https://github.com/yzddmr6/onepluspad-2pro-mainline",
        "builddate": now,
        "packager": "Unknown Packager",
        "size": sum(len(data) for data in content.values()),
        "arch": "any",
        "license": "LicenseRef-Proprietary",
        "depend": "linux-firmware-qcom",
    }
    pkginfo = "".join(f"{key} = {value}\n" for key, value in info.items()).encode()

    def described(name: str, data: bytes) -> str:
        # pacman 6 compares MD5, later versions SHA-256.
        md5 = hashlib.md5(data, usedforsecurity=False).hexdigest()
        return f"./{name} time={now}.0 size={len(data)} md5digest={md5} sha256digest={sha256(data)}"

    mtree = ["#mtree", "/set type=file uid=0 gid=0 mode=644", described(".PKGINFO", pkginfo)]
    entries = [(name, None) for name in folders] + list(content.items())
    for name, data in sorted(entries):
        if data is None:
            mtree.append(f"./{name} time={now}.0 mode=755 type=dir")
        else:
            mtree.append(described(name, data))

    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    with open(partial, "wb") as out:
        zstd = subprocess.Popen(["zstd", "-q", "-T0", "-c"], stdin=subprocess.PIPE, stdout=out)
        with tarfile.open(fileobj=zstd.stdin, mode="w|", format=tarfile.GNU_FORMAT) as tar:

            def add(name: str, data: bytes | None) -> None:
                member = tarfile.TarInfo(name)
                member.mtime = now
                member.uname = member.gname = "root"
                if data is None:
                    member.type, member.mode = tarfile.DIRTYPE, 0o755
                    tar.addfile(member)
                else:
                    member.size, member.mode = len(data), 0o644
                    tar.addfile(member, io.BytesIO(data))

            add(".PKGINFO", pkginfo)
            add(".MTREE", gzip.compress(("\n".join(mtree) + "\n").encode(), mtime=now))
            for name, data in sorted(entries):
                add(name, data)
        zstd.stdin.close()
        if zstd.wait():
            raise BuildError("zstd failed")
    os.replace(partial, path)


def collect(args: argparse.Namespace, manifest: dict, work: Path,
            modem: dict[str, bytes] | None = None) -> dict[str, bytes]:
    reader = None
    if args.adb:
        reader = Adb(work)
    elif args.rom_dir:
        reader = RomDir(args.rom_dir, work)
    sources = manifest["sources"]
    items = [item for item in manifest["files"]
             if args.check_coverage or sources[item["source"]]["type"] != "package"]
    files = dict(modem or {})
    files.update(extra_files(args.extra_dir, [i for i in items if i["install"] not in files]))
    partitions: dict[str, list[dict]] = {}
    for item in items:
        name = item["install"]
        if name in files:
            continue
        source = sources[item["source"]]
        if source["type"] == "stock-ota" and reader:
            partitions.setdefault(item["source_partition"], []).append(item)
        elif source["type"] == "git":
            try:
                if args.rocknix_dir and (args.rocknix_dir / item["source_path"]).is_file():
                    files[name] = verify(item, read_inside(args.rocknix_dir, item["source_path"]))
                elif args.fetch_rocknix:
                    files[name] = verify(item, fetch_rocknix(source, item))
            except BuildError as exc:
                if not args.check_coverage:
                    raise
                log(str(exc))
        elif source["type"] not in ("package", "stock-ota"):
            raise BuildError(f"cannot collect from a source of type {source['type']!r}")
    for partition, group in sorted(partitions.items()):
        found = reader.fetch(partition, group)
        for item in group:
            if item["source_path"] in found:
                try:
                    files[item["install"]] = verify(item, found[item["source_path"]])
                except BuildError as exc:
                    if not args.check_coverage:
                        raise
                    log(str(exc))

    missing = []
    for item in items:
        name = item["install"]
        kind = sources[item["source"]]["type"]
        if name not in files and kind != "package" and (args.fetch_upstream or args.upstream_dir):
            try:
                files[name] = upstream_file(args, item)
            except BuildError as exc:
                if not args.check_coverage:
                    raise
                log(str(exc))
        if name not in files:
            if not args.check_coverage:
                hint = " (try --fetch-rocknix or --rocknix-dir)" if kind == "git" else ""
                raise BuildError(f"{name} not found with matching size and SHA-256{hint}")
            missing.append(name)
    if args.check_coverage:
        log(f"found: {len(files)}, missing: {len(missing)}, total: {len(items)}")
        for name in missing:
            print(f"missing: {name}")
    return files


def main() -> int:
    parser = argparse.ArgumentParser(prog="build-local-firmware-pkg.sh")
    origin = parser.add_mutually_exclusive_group()
    origin.add_argument("--rom-dir", type=Path)
    origin.add_argument("--adb", action="store_true")
    parser.add_argument("--modem-dir", type=Path, help="read-only modem_a mount or extracted image/ directory")
    wifi = parser.add_mutually_exclusive_group()
    wifi.add_argument("--fetch-rocknix", action="store_true")
    wifi.add_argument("--rocknix-dir", type=Path)
    parser.add_argument("--stock-wifi-board", action="store_true")
    parser.add_argument("--extra-dir", type=Path, action="append", default=[])
    parser.add_argument("--fetch-upstream", action="store_true")
    parser.add_argument("--upstream-dir", type=Path)
    parser.add_argument("--check-coverage", action="store_true")
    parser.add_argument("--out", "--out-dir", type=Path)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--repo", type=Path, required=True, help=argparse.SUPPRESS)
    # Another manifest is only useful with synthetic files (tests).
    parser.add_argument("--manifest", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()

    manifest_path = args.manifest or args.repo / "firmware/manifest.json"
    try:
        manifest = load_manifest(manifest_path)
        scratch = args.work or args.repo / "work"
        scratch.mkdir(parents=True, exist_ok=True)
        modem = None
        if args.modem_dir:
            directory = args.modem_dir
            if (directory / "image").is_symlink():
                raise BuildError("unsafe modem image directory")
            if (directory / "image").is_dir():
                directory = directory / "image"
            manifest, modem = device_modem(directory, manifest)
            log(f"using {len(modem)} device modem files with local hashes")
        with tempfile.TemporaryDirectory(prefix="firmware.", dir=scratch) as tmp:
            files = collect(args, manifest, Path(tmp), modem)
        if args.check_coverage:
            return 0
        version = package_version(manifest)
        need_tool("zstd", "zstd")
        if args.stock_wifi_board:
            use_stock_board(files, check=args.manifest is None)
            log("using the tablet's own Wi-Fi board data")

        content = {f"usr/lib/firmware/{name}": data for name, data in files.items()}
        content["usr/share/opd2413/early-firmware.list"] = early_list(manifest)
        content["usr/share/opd2413/firmware-manifest.json"] = (
            (json.dumps(manifest, indent=2) + "\n").encode() if modem else manifest_path.read_bytes()
        )
        content["usr/share/licenses/opd2413-firmware/LICENSE"] = LICENSE_TEXT.encode()

        out = args.out or args.repo / "out"
        package = out / f"opd2413-firmware-{version}-1-any.pkg.tar.zst"
        write_package(package, version, content)
    except (BuildError, OSError, KeyError, ValueError) as exc:
        kind = "" if isinstance(exc, (BuildError, OSError)) else f"{type(exc).__name__}: "
        print(f"error: {kind}{exc}", file=sys.stderr)
        return 1
    log(f"{len(files)} files packaged: {package}")
    log("For your own tablet only. Install it with pacman -U; do not share it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
