# SPDX-License-Identifier: MIT
import contextlib
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import support

guard = support.load("pacman_guard", support.DEVICE / "lib/pacman-guard")

# What omarchy refresh pacman leaves behind on aarch64.
CLOBBERED = """\
# See the pacman.conf(5) manpage for option and repository directives

[options]
Color
HoldPkg = pacman glibc
Architecture = auto
SigLevel = Required DatabaseOptional

# pacman searches repositories in the order defined here.
[omarchy]
Server = https://pkgs.omarchy.org/stable/$arch

[core]
Include = /etc/pacman.d/mirrorlist
"""
FRAGMENT = (support.OMARCHY / "pacman-opd2413.conf").read_text().replace(
    "@REPO_URL@", "https://example.org/repo")


class PacmanGuard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.config = self.tmp / "pacman.conf"
        self.fragment = self.tmp / "fragment.conf"
        self.fragment.write_text(FRAGMENT)

    def run_guard(self, *extra):
        self.err = io.StringIO()
        with contextlib.redirect_stderr(self.err), contextlib.redirect_stdout(io.StringIO()):
            return guard.main(["--config", str(self.config), "--fragment", str(self.fragment), *extra])

    def restored(self, text):
        self.config.write_text(text)
        self.assertEqual(self.run_guard(), 0, self.err.getvalue())
        return self.config.read_text()

    def test_restores_everything_after_a_refresh(self):
        self.config.write_text(CLOBBERED)
        self.config.chmod(0o640)
        self.assertEqual(self.run_guard("--check"), 1)
        self.assertEqual(self.config.read_text(), CLOBBERED)
        for text in ("[opd2413] is not the first", "IgnorePkg lacks linux-omarchy",
                     "NoExtract lacks etc/mkinitcpio.conf.d/00-omarchy-hooks.conf",
                     "NoExtract lacks etc/mkinitcpio.conf.d/omarchy_hooks.conf"):
            self.assertIn(text, self.err.getvalue())

        text = self.restored(CLOBBERED)
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o640)
        lines = text.splitlines()
        headers = [line for line in lines if line.startswith("[")]
        self.assertEqual(headers, ["[options]", "[opd2413]", "[omarchy]", "[core]"])
        options = lines[lines.index("[options]") : lines.index("[opd2413]")]
        self.assertIn("IgnorePkg = linux-aarch64 linux-aarch64-headers linux-omarchy", options)
        self.assertIn("NoExtract = etc/mkinitcpio.conf.d/00-omarchy-hooks.conf", options)
        self.assertIn("NoExtract = etc/mkinitcpio.conf.d/omarchy_hooks.conf", options)
        self.assertIn("NoExtract = etc/mkinitcpio.conf.d/thunderbolt_module.conf", options)
        self.assertIn("Server = https://example.org/repo", lines)
        for line in CLOBBERED.splitlines():
            self.assertIn(line, lines)
        self.assertEqual(self.run_guard("--check"), 0)

    def test_is_idempotent(self):
        text = self.restored(CLOBBERED)
        self.assertEqual(self.restored(text), text)

    def test_keeps_other_values_and_adds_only_what_is_missing(self):
        text = self.restored(CLOBBERED.replace(
            "Color\n", "Color\nIgnorePkg = foo linux-aarch64\n#IgnorePkg = linux-omarchy\n"))
        self.assertIn("IgnorePkg = foo linux-aarch64\n", text)
        self.assertIn("IgnorePkg = linux-aarch64-headers linux-omarchy\n", text)

    def test_moves_the_repository_first_and_keeps_its_server(self):
        text = self.restored(CLOBBERED + "\n[opd2413]\nServer = https://mirror.example/x\n")
        self.assertLess(text.index("[opd2413]"), text.index("[omarchy]"))
        self.assertEqual(text.count("[opd2413]"), 1)
        self.assertIn("https://mirror.example/x", text)
        self.assertNotIn("https://example.org/repo", text)

    def test_fails_without_a_source_for_the_repository(self):
        self.config.write_text(CLOBBERED)
        self.fragment.unlink()
        self.assertEqual(self.run_guard(), 1)
        self.assertEqual(self.config.read_text(), CLOBBERED)

    def test_template_matches_the_rules(self):
        self.assertEqual(guard.problems(FRAGMENT), [])


class OmarchyHook(unittest.TestCase):
    """The hook must stop omarchy-refresh-pacman, which ignores failed hooks."""

    def refresh(self, guard_status):
        with tempfile.TemporaryDirectory() as name:
            tmp = Path(name)
            (tmp / "guard").write_text(f"#!/bin/bash\nexit {guard_status}\n")
            (tmp / "sudo").write_text('#!/bin/bash\nexec "$@"\n')
            hook = (support.DEVICE / "omarchy/10-opd2413-pacman-guard").read_text()
            (tmp / "hook").write_text(hook.replace("/usr/lib/opd2413/pacman-guard", f"{tmp}/guard"))
            # The relevant lines of omarchy-hook and omarchy-refresh-pacman 4.6.2.
            (tmp / "omarchy-hook").write_text(
                '#!/bin/bash\nset -e\nbash "$1" || echo "Hook failed: $1"\n')
            (tmp / "refresh").write_text(
                f'#!/bin/bash\nset -e\nomarchy-hook {tmp}/hook\necho UPGRADE\n')
            for script in ("guard", "sudo", "omarchy-hook", "refresh"):
                (tmp / script).chmod(0o755)
            return subprocess.run([str(tmp / "refresh")], capture_output=True, text=True,
                                  env={**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}"})

    def test_upgrade_runs_only_with_the_rules_in_place(self):
        self.assertIn("UPGRADE", self.refresh(0).stdout)
        failed = self.refresh(1)
        self.assertNotIn("UPGRADE", failed.stdout)
        self.assertNotEqual(failed.returncode, 0)


if __name__ == "__main__":
    unittest.main()
