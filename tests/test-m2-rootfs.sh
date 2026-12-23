#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Offline tests of the root filesystem builder: its configuration, package list,
# first-boot files, firmware check and workflow. Builds nothing; needs no root,
# network or tablet. Needs python3 and zstd; shellcheck and python3-yaml are used
# if present, and shellcheck is mandatory when CI is set.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

export PYTHONDONTWRITEBYTECODE=1
dir=installer/rootfs
builder=$dir/build-base-rootfs.sh
workflow=.github/workflows/build-rootfs.yml

fail() {
	echo "FAIL: $*" >&2
	exit 1
}
for tool in python3 zstd; do
	command -v "$tool" >/dev/null || fail "$tool is required"
done
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# Scripts
scripts=("$builder" "$dir/overlay/usr/local/lib/opd2413/firstboot-resize" tests/test-m2-rootfs.sh)
for script in "${scripts[@]}"; do
	bash -n "$script"
	[[ -x $script ]] || fail "not executable: $script"
done
if command -v shellcheck >/dev/null; then
	shellcheck -s bash -S warning "${scripts[@]}"
	echo 'ok: shell syntax and shellcheck'
elif [[ -n ${CI:-} ]]; then
	fail 'shellcheck is required in CI'
else
	echo 'ok: shell syntax (skipped: shellcheck is not installed)'
fi

# pacman configuration
python3 -I - "$dir/pacman-rootfs.conf" <<'PY'
import sys

sections = {}
for line in open(sys.argv[1], encoding="utf-8"):
    line = line.partition("#")[0].strip()
    if line.startswith("["):
        current = sections.setdefault(line.strip("[]"), {})
    elif line:
        key, _, value = (part.strip() for part in line.partition("="))
        current.setdefault(key, []).append(value)

mirror = ["https://arm-stable-mirror.omarchy.org/$arch/$repo"]
assert list(sections) == ["options", "opd2413", "omarchy", "core", "extra", "alarm"], list(sections)
options = sections["options"]
assert options["Architecture"] == ["aarch64"]
assert options["IgnorePkg"] == ["linux-aarch64 linux-aarch64-headers linux-omarchy"]
assert options["NoExtract"] == [
    "etc/mkinitcpio.conf.d/00-omarchy-hooks.conf",
    "etc/mkinitcpio.conf.d/omarchy_hooks.conf",
    "etc/mkinitcpio.conf.d/thunderbolt_module.conf",
]
assert options["SigLevel"] == ["Required DatabaseOptional"]
server = "https://github.com/treant5612/onepluspad-2pro-omarchy/releases/download/repo"
assert sections["opd2413"] == {"SigLevel": ["Optional TrustAll"], "Server": [server]}
assert sections["omarchy"] == {"Server": ["https://pkgs.omarchy.org/stable/$arch"]}
for name in ("core", "extra", "alarm"):
    assert sections[name] == {"Server": mirror}, name
PY
python3 packages/opd2413-device/src/lib/pacman-guard --check --config "$dir/pacman-rootfs.conf"
echo 'ok: pacman configuration'

# Package list
if grep -vnE '^(#.*|[a-z0-9][a-z0-9@._+-]*)?$' "$dir/packages.list"; then
	fail 'packages.list: malformed lines'
fi
[[ $(grep '^# @profile' "$dir/packages.list" | tr '\n' ' ') == '# @profile minimal # @profile omarchy ' ]] ||
	fail 'packages.list: unexpected profile sections'
"$builder" --profile minimal --print-packages >"$tmp/minimal"
"$builder" --print-packages >"$tmp/omarchy"
[[ $(grep -vcE '^(#|$)' "$dir/packages.list") == $(wc -l <"$tmp/omarchy") ]] ||
	fail 'packages.list: a package is outside the profile sections'
[[ -z $(sort "$tmp/omarchy" | uniq -d) ]] || fail 'packages.list: duplicate packages'
if grep -xE 'opd2413-firmware|linux-aarch64(-headers)?|linux-omarchy|google-chrome|obsidian|superwhisper-bin' "$tmp/omarchy"; then
	fail 'packages.list: the packages above must not be installed'
fi
for package in base openssh networkmanager linux-opd2413 opd2413-audio opd2413-device; do
	grep -qxF "$package" "$tmp/minimal" || fail "minimal lacks $package"
done
for package in omarchy omarchy-settings opd2413-omarchy; do
	grep -qxF "$package" "$tmp/omarchy" || fail "omarchy lacks $package"
	! grep -qxF "$package" "$tmp/minimal" || fail "minimal contains $package"
done
echo 'ok: package list'

# Options
for args in '--profile other' '--version ../x' '--repo-url http://example.org' '--profile' '--unknown'; do
	# shellcheck disable=SC2086
	! "$builder" $args --print-packages >/dev/null 2>&1 || fail "accepted: $args"
done
echo 'ok: builder options'

# Files of the installed system
awk '!/^#/ && NF != 6 { exit 1 }' "$dir/overlay/etc/fstab" || fail 'fstab: malformed'
[[ $(awk '!/^#/ { print $1, $2, $3 }' "$dir/overlay/etc/fstab") == \
'PARTLABEL=linux_data / btrfs
PARTLABEL=linux_data /home btrfs
PARTLABEL=linux_data /var/log btrfs
PARTLABEL=linux_data /var/cache/pacman/pkg btrfs
PARTLABEL=linux_data /.snapshots btrfs
PARTLABEL=linux_rootfs /boot/erhai-vol ext4' ]] || fail 'fstab: unexpected mounts'
for unit in "$dir"/overlay/etc/systemd/system/*.service; do
	grep -qF "${unit##*/}" "$builder" || fail "not enabled: ${unit##*/}"
	grep -q '^ConditionPathExists=/var/lib/opd2413/\.' "$unit" || fail "no sentinel: $unit"
done
echo 'ok: fstab and first-boot units'

# The firmware check accepts what may be published and refuses the rest.
python3 - "$dir/check-firmware-free.py" "$tmp" <<'PY'
import hashlib
import importlib.util
from pathlib import Path
import subprocess
import sys

spec = importlib.util.spec_from_file_location("checker", sys.argv[1])
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)
tmp = Path(sys.argv[2])
secret = b"made-up vendor content"
manifest = {
    "files": [
        {"install": "ath12k/x/amss.bin", "source": "rocknix", "size": len(secret),
         "sha256": hashlib.sha256(secret).hexdigest()},
        {"install": "qcom/gen80000_sqe.fw", "source": "linux-firmware-qcom", "size": 2,
         "sha256": hashlib.sha256(b"ok").hexdigest()},
    ]
}
db = "var/lib/pacman/local/linux-firmware-qcom-20261124-1/files"
zap = "usr/lib/firmware/qcom/sm8750/gen80000_zap.mbn"
clean = {"usr/lib/firmware/qcom/gen80000_sqe.fw": b"ok", zap: b"zap",
         db: f"%FILES%\n{zap}\n".encode()}


def problems(number, files):
    root = tmp / f"root{number}"
    for name, data in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    (root / "usr/dangling").symlink_to("/nonexistent")
    tarball = tmp / f"{number}.tar.zst"
    subprocess.run(["tar", "-C", root, "--zstd", "-cf", tarball, "."], check=True)
    results = [
        checker.check(entries, manifest)
        for entries in (checker.directory_entries(root), checker.tarball_entries(tarball))
    ]
    assert results[0][0] == results[1][0] == len(files) + 1, results
    assert sorted(results[0][1]) == sorted(results[1][1]), results
    return results[0][1]


assert problems(0, clean) == []
bad = [
    {"usr/lib/firmware/qcom/sm8750/erhai/gen80000_zap.mbn": b"x"},
    {"opt/nt36536-xn242.bin": b"x"},
    {"usr/lib/firmware/qcom/sm8750/erhai/adsp.mdt.zst": b"x"},
    {"usr/lib/firmware/awinic/erhai/aw88261_acf.bin": b"x"},
    {"usr/lib/firmware/qcom/sm8750/erhai/vpu35_4v.mbn": b"x"},
    {"usr/lib/firmware/qca/gngbtfw20.mbn": b"x"},
    {"usr/lib/firmware/ath12k/x/amss.bin": b"x"},
    {"home/renamed": secret},
    {"var/lib/pacman/local/opd2413-firmware-1.0-1/desc": b"x"},
    {db: b"%FILES%\n"},
]
for number, extra in enumerate(bad, 1):
    assert problems(number, clean | extra), extra
PY
echo 'ok: firmware check'

# Workflow
if python3 -c 'import yaml' 2>/dev/null; then
	python3 - "$workflow" <<'PY'
import sys
import yaml

with open(sys.argv[1], encoding="utf-8") as fp:
    workflow = yaml.safe_load(fp)
# YAML 1.1 reads the key "on" as true.
inputs = workflow[True]["workflow_dispatch"]["inputs"]
assert inputs["profile"]["options"] == ["minimal", "omarchy"]
assert inputs["publish"]["default"] is False
assert workflow["permissions"] == {"contents": "read"}
for name, job in workflow["jobs"].items():
    assert job["runs-on"] == "ubuntu-24.04-arm", name
PY
	echo 'ok: workflow'
else
	! grep -P '\t' "$workflow" || fail 'workflow: tabs'
	for key in 'on:' 'permissions:' 'jobs:'; do
		grep -qx "$key" "$workflow" || fail "workflow: no $key"
	done
	echo 'ok: workflow structure (skipped: python3-yaml is not installed)'
fi
[[ $(grep 'runs-on:' "$workflow" | sort -u) == *'runs-on: ubuntu-24.04-arm' ]] || fail 'workflow: runner'
# The same pinned actions as the package workflow.
while IFS= read -r action; do
	[[ $action =~ @[0-9a-f]{40}\  ]] || fail "not pinned: $action"
	grep -qF "$action" .github/workflows/build-repo.yml || fail "differs from build-repo.yml: $action"
done < <(grep -oE 'uses: .*' "$workflow")
echo 'ok: pinned actions'

echo 'All root filesystem tests passed'
