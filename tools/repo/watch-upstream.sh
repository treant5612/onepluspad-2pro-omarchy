#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Compare the sources this project depends on with what it last saw. Prints a
# Markdown report whose last line is a state comment. Needs curl, git and jq.
#
#   watch-upstream.sh [PREVIOUS_REPORT]
#
# Exit status: 0 nothing new, 10 changes, anything else is an error.
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
previous=${1:-}

old() {
	[[ -n $previous && -s $previous ]] || return 0
	tr -d '\r' <"$previous" | sed -n "s/^<!-- state: .*$1=\([^ ]*\) .*-->\$/\1/p" | tail -n 1
}

lock=$repo/kernel/source.json
kernel_url=$(jq -er .kernel.repository "$lock")
kernel_locked=$(jq -er .kernel.commit "$lock")
kernel_head=$(git ls-remote "$kernel_url" HEAD | cut -f1)
[[ $kernel_head =~ ^[0-9a-f]{40}$ ]] || { echo "cannot read HEAD of $kernel_url" >&2; exit 1; }

auth=()
[[ -z ${GH_TOKEN:-} ]] || auth=(--header "Authorization: Bearer $GH_TOKEN")
omarchy=$(curl -fsSL --retry 3 "${auth[@]}" \
	https://api.github.com/repos/omacom/omarchy/releases/latest | jq -er .tag_name)
[[ $omarchy =~ ^[A-Za-z0-9._-]+$ ]] || { echo 'unexpected Omarchy tag' >&2; exit 1; }

modified=$(curl -fsSI --retry 3 https://arm-stable-mirror.omarchy.org/aarch64/extra/extra.db |
	tr -d '\r' | sed -n 's/^[Ll]ast-[Mm]odified: //p')
mirror=$(date -u -d "${modified:?no Last-Modified header}" +%Y-%m-%dT%H:%M:%SZ)

old_kernel=$(old kernel) old_omarchy=$(old omarchy) old_mirror=$(old mirror)
changed=0
note() {
	# note OLD NEW
	if [[ -z $1 ]]; then
		echo 'first check'
	elif [[ $1 == "$2" ]]; then
		echo unchanged
	else
		echo "**changed** (was \`$1\`)"
	fi
}
[[ ${old_kernel:-$kernel_locked} == "$kernel_head" ]] || changed=1
[[ ${old_omarchy:-$omarchy} == "$omarchy" ]] || changed=1
[[ ${old_mirror:-$mirror} == "$mirror" ]] || changed=1

kernel_state='same as kernel/source.json'
if [[ $kernel_head != "$kernel_locked" ]]; then
	kernel_state="[ahead of the lock]($kernel_url/compare/$kernel_locked...$kernel_head)"
fi

cat <<REPORT
| Source | Now | Since the last check |
|---|---|---|
| linux-sm8750 \`HEAD\` | \`${kernel_head:0:12}\`, $kernel_state | $(note "$old_kernel" "$kernel_head") |
| Omarchy release | \`$omarchy\` | $(note "$old_omarchy" "$omarchy") |
| Arch Linux ARM stable mirror, \`extra.db\` | $mirror | $(note "$old_mirror" "$mirror") |

The lock in \`kernel/source.json\` is \`${kernel_locked:0:12}\`. It is only changed by hand, after testing.

<!-- state: kernel=$kernel_head omarchy=$omarchy mirror=$mirror -->
REPORT
if [[ $changed -ne 0 ]]; then
	exit 10
fi
