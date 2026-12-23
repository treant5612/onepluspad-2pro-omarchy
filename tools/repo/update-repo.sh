#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Add packages to the [opd2413] repository, a GitHub release that serves as a
# flat directory. Needs gh (authenticated), repo-add and bsdtar.
#
#   update-repo.sh PACKAGE_DIR
#
# GITHUB_REPOSITORY selects the repository and REPO_TAG the release (default:
# repo). REPO_GPG_KEY, if set, is the fingerprint of a secret key in the current
# keyring; packages and database are then signed.
#
# Packages already in the repository stay. A published version is never
# replaced, since pacman caches files by name: raise pkgrel instead.
set -euo pipefail
shopt -s nullglob

dir=$(cd "${1:?usage: update-repo.sh PACKAGE_DIR}" && pwd)
: "${GITHUB_REPOSITORY:?}"
tag=${REPO_TAG:-repo}
db=opd2413.db.tar.gz

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
gh_release() { gh release "$1" "$tag" --repo "$GITHUB_REPOSITORY" "${@:2}"; }

# Tell "there is no release yet" from "GitHub did not answer": treating an
# error as an empty repository would drop every package from the database.
releases=$(gh api --paginate "repos/$GITHUB_REPOSITORY/releases" --jq '.[].tag_name')
if ! grep -qxF "$tag" <<<"$releases"; then
	gh_release create --title '[opd2413] pacman repository' --latest=false --notes \
		'Rolling pacman repository. Contains no vendor firmware; see firmware/README.md.'
fi
published=
assets=$(gh_release view --json assets --jq '.assets[].name')

cd "$tmp"
if grep -qxF "$db" <<<"$assets"; then
	gh_release download --pattern "$db" --pattern opd2413.files.tar.gz
	[[ -s $db && -s opd2413.files.tar.gz ]]
	# File names the database refers to. An asset it does not know is left over
	# from an interrupted upload and may be replaced.
	published=$(bsdtar -xOf "$db" | sed -n '/^%FILENAME%$/{n;p}')
elif [[ $assets == *.pkg.tar.* ]]; then
	echo "the release has packages but no $db; repair it by hand" >&2
	exit 1
fi

new=()
for package in "$dir"/*.pkg.tar.zst "$dir"/*.pkg.tar.xz; do
	name=${package##*/}
	# GitHub renames assets with other characters, which would break the URLs.
	[[ $name =~ ^[A-Za-z0-9._-]+$ ]] || { echo "unsupported file name: $name" >&2; exit 1; }
	if grep -qxF "$name" <<<"$published"; then
		echo "::warning::$name is already published and was kept; raise pkgrel to replace it"
		continue
	fi
	cp "$package" .
	new+=("$name")
done
if [[ ${#new[@]} -eq 0 ]]; then
	echo 'nothing new to publish'
	exit 0
fi

sign=()
uploads=("${new[@]}")
if [[ -n ${REPO_GPG_KEY:-} ]]; then
	sign=(--sign --key "$REPO_GPG_KEY")
	for name in "${new[@]}"; do
		gpg --batch --yes --local-user "$REPO_GPG_KEY" --detach-sign --no-armor "$name"
		uploads+=("$name.sig")
	done
fi
repo-add "${sign[@]}" "$db" "${new[@]}"

# Assets cannot be symlinks, so publish both names pacman and repo-add use.
databases=()
for kind in db files; do
	rm -f "opd2413.$kind"
	cp "opd2413.$kind.tar.gz" "opd2413.$kind"
	databases+=("opd2413.$kind" "opd2413.$kind.tar.gz")
	if [[ -n ${REPO_GPG_KEY:-} ]]; then
		rm -f "opd2413.$kind.sig"
		cp "opd2413.$kind.tar.gz.sig" "opd2413.$kind.sig"
		databases+=("opd2413.$kind.sig" "opd2413.$kind.tar.gz.sig")
	fi
done

# Packages first: the database must never name a file that is not there yet.
gh_release upload --clobber "${uploads[@]}"
gh_release upload --clobber "${databases[@]}"
printf 'published: %s\n' "${new[@]}"
