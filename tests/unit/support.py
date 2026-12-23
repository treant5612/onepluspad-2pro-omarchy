# SPDX-License-Identifier: MIT
"""Helpers shared by the unit tests: loading scripts and synthetic boot files."""

import importlib.machinery
import importlib.util
from pathlib import Path
import struct
import sys

REPO = Path(__file__).resolve().parents[2]
DEVICE = REPO / "packages/opd2413-device/src"
OMARCHY = REPO / "packages/opd2413-omarchy/src"
RELEASE = "7.4.0-rc2-1-opd2413"

sys.dont_write_bytecode = True


def load(name: str, path: Path):
    """Import a script that has no .py suffix."""
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


def kernel_image(release: str = RELEASE, machine: int = 0xAA64, build: str = "#1") -> bytes:
    """The parts of an arm64 Image with an EFI stub that the boot contract names."""
    image = bytearray(512)
    image[0:2] = b"MZ"
    image[56:60] = b"ARMd"
    struct.pack_into("<I", image, 60, 64)
    image[64:68] = b"PE\0\0"
    struct.pack_into("<H", image, 68, machine)
    return bytes(image) + f"Linux version {release} (test@opd2413) {build}\0".encode()


def device_tree(compatible: bytes = b"oneplus,erhai\0qcom,sm8750\0") -> bytes:
    body = b"\0" * 32 + compatible
    return struct.pack(">2I", 0xD00DFEED, 8 + len(body)) + body


def cpio(names: list[str]) -> bytes:
    out = b""
    for name in [*names, "TRAILER!!!"]:
        raw = name.encode() + b"\0"
        fields = [0, 0o40755, 0, 0, 1, 0, 0, 0, 0, 0, 0, len(raw), 0]
        entry = b"070701" + b"".join(b"%08x" % f for f in fields) + raw
        out += entry + b"\0" * (-len(entry) % 4)
    return out


def initrd(release: str = RELEASE) -> bytes:
    return cpio(["usr", f"usr/lib/modules/{release}", f"usr/lib/modules/{release}/modules.dep"])
