# SPDX-License-Identifier: MIT
"""Static checks of the PKGBUILDs, the firmware manifest and the workflows."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

import support

REPO = support.REPO
PACKAGES = sorted(p.parent for p in (REPO / "packages").glob("*/PKGBUILD"))
FIELDS = ("pkgname", "pkgver", "pkgrel", "arch", "license")


def variables(package: Path, *names: str) -> dict[str, list[str]]:
    """Source a PKGBUILD, as makepkg does, and return some of its variables."""
    script = 'set -e; source ./PKGBUILD; for n; do declare -n v=$n; printf "%s\\0" "$n" "${v[@]}" ""; done'
    out = subprocess.run(["bash", "-c", script, "bash", *names], cwd=package, check=True,
                         stdout=subprocess.PIPE, text=True).stdout
    result = {}
    values = iter(out.split("\0"))
    for name in names:
        assert next(values) == name
        result[name] = list(iter(lambda: next(values), ""))
    return result


class Pkgbuilds(unittest.TestCase):
    def test_all_packages_are_present(self):
        self.assertEqual([p.name for p in PACKAGES],
                         ["linux-opd2413", "opd2413-audio", "opd2413-device", "opd2413-omarchy"])

    def test_required_fields(self):
        for package in PACKAGES:
            with self.subTest(package.name):
                subprocess.run(["bash", "-n", str(package / "PKGBUILD")], check=True)
                values = variables(package, *FIELDS)
                for field in FIELDS:
                    self.assertTrue(values[field], f"{field} is not set")
                self.assertEqual(values["pkgname"][0], package.name)
                self.assertRegex(values["pkgver"][0], r"^[A-Za-z0-9.+_]+$")
                self.assertRegex(values["pkgrel"][0], r"^[0-9]+$")
                self.assertLessEqual(set(values["arch"]), {"aarch64", "any"})

    def test_sources_are_pinned(self):
        for package in PACKAGES:
            values = variables(package, "source", "sha256sums")
            self.assertEqual(len(values["source"]), len(values["sha256sums"]), package.name)
            for source, checksum in zip(values["source"], values["sha256sums"]):
                with self.subTest(source):
                    self.assertRegex(checksum, r"^[0-9a-f]{64}$")
                    if "://" in source:
                        self.assertRegex(source, r"::https://.*[/][0-9a-f]{40}[/.]")
                    else:
                        data = (package / source).read_bytes()
                        self.assertEqual(hashlib.sha256(data).hexdigest(), checksum, "run updpkgsums")

    def test_kernel_matches_the_lock(self):
        lock = json.loads((REPO / "kernel/source.json").read_text())
        values = variables(REPO / "packages/linux-opd2413", "_commit", "_fragments", "url")
        self.assertEqual(values["_commit"], [lock["kernel"]["commit"]])
        fragments = [re.sub(r"^.*(?=arch/arm64/configs/)", "", f)
                     for f in lock["config"]["upstream_fragments"]]
        self.assertEqual([Path(f).name for f in values["_fragments"]],
                         [Path(f).name for f in fragments])

    def test_text_files_carry_a_license(self):
        roots = ("packages", "tests", "tools", "firmware", ".github")
        for root in roots:
            for path in (REPO / root).rglob("*"):
                if not path.is_file() or "__pycache__" in path.parts:
                    continue
                # cmdline.example has to stay a single line of kernel options.
                if path.suffix in (".md", ".json") or path.name == "cmdline.example":
                    continue
                # Patches keep the license of the kernel file they change.
                license_id = "GPL-2.0-" if path.suffix == ".patch" else "MIT"
                with self.subTest(path.relative_to(REPO)):
                    head = path.read_text().splitlines()[:5]
                    self.assertTrue(any(f"SPDX-License-Identifier: {license_id}" in line for line in head))

    def test_kernel_patches(self):
        package = REPO / "packages/linux-opd2413"
        values = variables(package, "source")
        patches = sorted(p.name for p in package.glob("*.patch"))
        self.assertEqual(sorted(s for s in values["source"] if s.endswith(".patch")), patches)
        for name in patches:
            with self.subTest(name):
                self.assertRegex((package / name).read_text(),
                                 r"(?m)^Backport of mainline Linux commit [0-9a-f]{40},$")


class Units(unittest.TestCase):
    def test_boot_counter_is_cleared_late(self):
        unit = (support.DEVICE / "systemd/erhai-boot-healthy.service").read_text()
        after = " ".join(re.findall(r"^After=(.*)$", unit, re.M)).split()
        self.assertIn("display-manager.service", after)
        self.assertIn("systemd-user-sessions.service", after)
        self.assertRegex(unit, r"(?m)^WantedBy=graphical\.target$")
        self.assertRegex(unit, r"(?m)^ExecStart=.*boot-switch clear-attempts")

    def test_bluetooth_address_service_matches_its_rule(self):
        rule = (support.DEVICE / "udev/90-opd2413-bt-address.rules").read_text()
        wanted = re.search(r'ENV\{SYSTEMD_WANTS\}\+="([^"]+)"', rule)[1]
        unit = (support.DEVICE / "systemd" / wanted.replace("%k", "")).read_text()
        # USB adapters must keep their own address.
        self.assertIn('DEVPATH=="*/898000.serial/*"', rule)
        helper = re.search(r"(?m)^ExecStart=/usr/lib/opd2413/(\S+) %i$", unit)[1]
        self.assertTrue((support.DEVICE / "lib" / helper).is_file())
        installed = re.search(r"/lib/\{([^}]*)\}", (support.DEVICE.parent / "PKGBUILD").read_text())[1]
        self.assertIn(helper, installed.split(","))
        # No access to the partitions of AGENTS.md section 1. Bluetooth sockets
        # exist only in the initial network namespace.
        self.assertRegex(unit, r"(?m)^PrivateDevices=yes$")
        self.assertRegex(unit, r"(?m)^ProtectSystem=strict$")
        self.assertNotIn("PrivateNetwork", unit)


class Manifest(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((REPO / "firmware/manifest.json").read_text())

    def test_matches_the_schema(self):
        try:
            import jsonschema
        except ImportError:
            if os.environ.get("CI"):
                raise
            self.skipTest("python3-jsonschema is not installed")
        schema = json.loads((REPO / "firmware/manifest.schema.json").read_text())
        jsonschema.Draft7Validator.check_schema(schema)
        jsonschema.Draft7Validator(schema).validate(self.manifest)

    def test_can_be_packaged(self):
        tool = support.load("local_firmware_pkg", REPO / "firmware/lib/local_firmware_pkg.py")
        manifest = tool.load_manifest(REPO / "firmware/manifest.json")
        self.assertEqual(tool.package_version(manifest), "11.C.34.1340")
        early = tool.early_list(manifest).decode()
        self.assertGreater(early.count("\n"), 1)


class Workflows(unittest.TestCase):
    def test_actions_are_pinned(self):
        for path in (REPO / ".github/workflows").glob("*.yml"):
            for use in re.findall(r"uses: *(\S+)", path.read_text()):
                with self.subTest(f"{path.name}: {use}"):
                    self.assertRegex(use, r"@[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()
