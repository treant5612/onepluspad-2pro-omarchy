#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Packaging tests: package metadata, firmware manifest and the behaviour of the
# device scripts. Uses made-up files only; needs no root, network or tablet.
# Needs python3 and zstd; python3-jsonschema and shellcheck are used if present
# and are mandatory when CI is set.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

export PYTHONDONTWRITEBYTECODE=1

for tool in python3 zstd; do
	command -v "$tool" >/dev/null || { echo "FAIL: $tool is required" >&2; exit 1; }
done

# Scripts without a .sh suffix are not covered by check-repo.sh.
scripts=()
while IFS= read -r -d '' file; do
	case $file in *.md | *.json | *.lua) continue ;; esac
	if [[ $file == */PKGBUILD || $file == *.install || $file == *.sh ||
		$(head -n 1 "$file") == '#!'*bash* ]]; then
		bash -n "$file"
		scripts+=("$file")
	fi
done < <(find packages firmware tools tests -type f -print0 | sort -z)
echo "ok: shell syntax (${#scripts[@]} files)"

if command -v shellcheck >/dev/null; then
	# PKGBUILD variables are read by makepkg (SC2034), and makepkg provides
	# srcdir and others, stops on a failed cd and makes pkgname a plain string in
	# package functions (SC2154, SC2164, SC2128).
	shellcheck -s bash -S warning -e SC2034,SC2128,SC2154,SC2164 "${scripts[@]}"
	echo 'ok: shellcheck'
elif [[ -n ${CI:-} ]]; then
	echo 'FAIL: shellcheck is required in CI' >&2
	exit 1
else
	echo 'skipped: shellcheck is not installed'
fi

python3 -m unittest discover -s tests/unit
echo 'All packaging tests passed'
