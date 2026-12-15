#!/usr/bin/env bash
# Install the pinned Node.js LTS release into .tools/node (project-local).
# Node is needed only to build and test the frontend; the installed
# application never requires it.
set -euo pipefail

NODE_VERSION="v26.15.0"
declare -A NODE_SHA256=(
  [linux-x64]="8cca2e7a67e8e7d21ba7929638b18c5ad1c77a3229c1105b687dd1522b7c3fc6"
  [linux-arm64]="9e5b85bcf94d014fa1790a3215f9d72974ad5832fa9f9b9459fa01d415fd30af"
)

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
dest="$root/.tools/node"

case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) platform="linux-x64" ;;
  Linux-aarch64) platform="linux-arm64" ;;
  *) echo "unsupported platform: $(uname -s)-$(uname -m)" >&2; exit 2 ;;
esac

if [[ -x "$dest/bin/node" ]] && [[ "$("$dest/bin/node" --version)" == "$NODE_VERSION" ]]; then
  echo "Node $NODE_VERSION already installed in $dest"
  exit 0
fi

archive="node-$NODE_VERSION-$platform.tar.xz"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

echo "Downloading $archive"
curl -fsSL --proto '=https' "https://nodejs.org/dist/$NODE_VERSION/$archive" -o "$tmp/$archive"
echo "${NODE_SHA256[$platform]}  $tmp/$archive" | sha256sum --check --quiet

rm -rf "$dest"
mkdir -p "$dest"
tar -xJf "$tmp/$archive" -C "$dest" --strip-components=1
echo "Installed Node $("$dest/bin/node" --version) in $dest"
