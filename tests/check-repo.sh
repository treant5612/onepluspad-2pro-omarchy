#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Repository checks: compliance, metadata and syntax. Needs git and python3.
# Looks at tracked files and at untracked files that are not ignored, so that
# problems show up before they are staged.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
[[ "$(git rev-parse --show-toplevel)" == "$(pwd -P)" ]] || {
	echo "FAIL: not at the top level of a Git repository" >&2
	exit 1
}

failures=0
section_failures=0
fail() {
	printf 'FAIL: %s\n' "$*" >&2
	failures=$((failures + 1))
	section_failures=$((section_failures + 1))
}
finish() {
	[[ $section_failures -ne 0 ]] || printf 'ok: %s\n' "$1"
	section_failures=0
}

mapfile -d '' -t files < <(git ls-files -z --cached --others --exclude-standard | sort -zu)
[[ ${#files[@]} -gt 0 ]] || { echo "FAIL: no files to check" >&2; exit 1; }

# 1. Forbidden file types. .mdt and .bNN are split Qualcomm firmware images.
shopt -s nocasematch
for f in "${files[@]}"; do
	case "$f" in
	*.mbn | *.fw | *.bin | *.elf | *.mdt | *.b[0-9][0-9] | *.img | *.raw | *.sparse | *.iso | \
		*.zip | *.tar.zst | *.pkg.tar.zst.sig)
		fail "forbidden file type: $f" ;;
	esac
done
shopt -u nocasematch
finish "no forbidden file types"

# 2. Binary content under another name; only images are expected to be binary.
for f in "${files[@]}"; do
	[[ -f $f && ! -L $f ]] || continue
	case "$f" in *.png | *.jpg | *.jpeg | *.webp | *.gif) continue ;; esac
	if LC_ALL=C grep -qaP '\x00' -- "$f"; then
		fail "binary content: $f"
	fi
done
finish "no unexpected binary content"

# 3. Local-only directories
while IFS= read -r -d '' f; do
	fail "file in a local-only directory is tracked: $f"
done < <(git ls-files -z --cached -- .dev private out work cache dl)
finish "no tracked files in local-only directories"

# 4. Required files
for f in LICENSE NOTICE AGENTS.md README.md \
	LICENSES/{MIT,GPL-2.0-only,BSD-3-Clause,BSD-2-Clause-Patent}.txt; do
	[[ -s $f ]] || fail "missing or empty: $f"
done
for f in LICENSES/*; do
	[[ -s $f ]] || fail "empty: $f"
done
finish "required files present"

# 5. Metadata
for f in kernel/source.json firmware/manifest.schema.json firmware/manifest.json; do
	python3 -m json.tool "$f" >/dev/null || fail "invalid JSON: $f"
done
python3 - <<'PY' || fail "kernel/source.json is not a valid kernel lock"
import json, pathlib, re, sys
lock = json.loads(pathlib.Path("kernel/source.json").read_text())
errors = []
if not re.fullmatch(r"[0-9a-f]{40}", str(lock.get("kernel", {}).get("commit", ""))):
    errors.append("kernel.commit is not a 40-digit hexadecimal SHA")
for path in lock.get("config", {}).get("local_fragments", []):
    if not pathlib.Path(path).is_file():
        errors.append(f"missing local fragment: {path}")
for error in errors:
    print(f"kernel/source.json: {error}", file=sys.stderr)
sys.exit(bool(errors))
PY
finish "metadata valid"

# 6. Shell syntax
for f in "${files[@]}"; do
	[[ $f == *.sh && -f $f ]] || continue
	bash -n "$f" || fail "shell syntax: $f"
done
finish "shell syntax"

# 7. Private paths, device identifiers and credentials. The patterns are
# written so that they do not match their own source text.
scan() {
	local label=$1 pattern=$2 hits
	# File and line only: a CI log must not repeat the leaked value.
	hits=$(printf '%s\0' "${files[@]}" |
		LC_ALL=C xargs -0 -r grep -nHIsE -e "$pattern" -- | cut -d: -f1,2) || true
	[[ -z $hits ]] || fail "$label:"$'\n'"$hits"
}
scan "home directory path" '/home/[A-Za-z_][A-Za-z0-9._-]*'
scan "Windows user path" '[A-Za-z]:\\Users\\'
scan "device serial number" '(adb|fastboot) +-s +[0-9a-f]{8}'
scan "MAC or Bluetooth address" '(^|[^0-9A-Fa-f:])([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}([^0-9A-Fa-f:]|$)'
scan "private IP address" '(^|[^0-9.])(10\.[0-9]{1,3}|192\.168|172\.(1[6-9]|2[0-9]|3[01]))\.[0-9]{1,3}\.[0-9]{1,3}([^0-9.]|$)'
scan "private key" '-----BEGIN [A-Z ]*PRIVATE KEY'
scan "GitHub token" '(gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{40})'
finish "no private paths, device identifiers or credentials"

if [[ $failures -ne 0 ]]; then
	printf '%d check(s) failed\n' "$failures" >&2
	exit 1
fi
printf 'All repository checks passed (%d files)\n' "${#files[@]}"
