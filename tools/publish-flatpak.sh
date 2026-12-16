#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

[[ ${1:-} == --publish ]] || { echo "Usage: bash tools/publish-flatpak.sh --publish"; exit 1; }
cd "$(dirname "$0")/.."
id=io.github.AtomicForge.Ada
key=5E9F29EB55AFC45E9403D6E0BCD38AF86188E489
sha=$(git rev-parse HEAD)
gpg --list-secret-keys "$key" >/dev/null

# Use committed sources only. The builder needs a path visible inside its sandbox.
work=$(mktemp -d "$HOME/ada-release.XXXXXXXX")
echo "Release directory: $work"
mkdir "$work/src"
git archive "$sha" | tar -x -C "$work/src"
cd "$work"
git clone --single-branch --branch main https://github.com/AtomicForge/ada-flatpak.git dist
[[ $(gpg --show-keys --with-colons dist/ada.gpg | awk -F: '$1=="fpr"{print $10}') == "$key" ]] ||
    { echo "Unexpected repository key" >&2; exit 1; }

flatpak run org.flatpak.Builder --user --default-branch=stable build "src/$id.yaml"
mkdir -p dist/repo/refs/remotes dist/repo/state
flatpak build-export --no-update-summary --gpg-sign="$key" --exclude='/lib/debug/*' \
    --subject="Source https://github.com/AtomicForge/ADA/commit/$sha" dist/repo build stable
flatpak build-update-repo --generate-static-deltas --gpg-sign="$key" dist/repo

# Verify with the public key in a disposable installation before publishing.
export FLATPAK_USER_DIR="$work/check"
flatpak remote-add --user --gpg-import=dist/ada.gpg ada-check "file://$work/dist/repo"
flatpak install --user --noninteractive --no-deps --no-related ada-check "$id//stable"
git -C dist add -A -- repo
git -C dist commit -m "Publish ADA from $sha"
git -C dist push origin HEAD:main
