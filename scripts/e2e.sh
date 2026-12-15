#!/usr/bin/env bash
# Install the release bundle into a clean environment without network access
# and run the end-to-end workflow against it.
#
#   scripts/e2e.sh             build the bundle first (scripts/package.sh)
#   scripts/e2e.sh --no-build  use the bundle already in dist/release/
#
# Clean means: a new empty HOME, a minimal environment, a fresh virtual
# environment created by Python 3.12 from the bundle alone. Where unprivileged
# network namespaces are available (unshare), installing and running happen
# with no network but loopback, which proves offline operation.
# Screenshots go to dist/screenshots/, the test report to dist/test-results/.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"
[[ "${1:-}" == "--no-build" ]] || scripts/package.sh

python="$(command -v "${PYTHON:-python3.12}")"
node_bin="$root/.tools/node/bin"
[[ -x "$node_bin/node" ]] || node_bin="$(dirname "$(command -v node)")"
browsers="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
archive="$(ls -t dist/release/switchyard-*.tar.gz | head -n 1)"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/home" "$work/bundle"
tar -C "$work/bundle" -xzf "$archive"
bundle="$(echo "$work"/bundle/switchyard-*)"
(cd "$bundle" && sha256sum --quiet -c SHA256SUMS)

shots="$root/dist/screenshots"
results="$root/dist/test-results"
rm -rf "$shots" "$results"
mkdir -p "$shots" "$results"

isolate=()
if unshare -rn true 2>/dev/null; then
  isolate=(unshare -rn)
  echo "== offline: no network but loopback"
else
  echo "== warning: unshare is not available; running with the network present" >&2
fi

clean_env=(env -i "HOME=$work/home" "PATH=$node_bin:/usr/bin:/bin" "LANG=C.UTF-8" "TMPDIR=$work"
  "PYTHON=$python" "PLAYWRIGHT_BROWSERS_PATH=$browsers"
  "SWITCHYARD_BIN=$work/env/bin/switchyard" "SWITCHYARD_SHOTS=$shots")

script='
set -e
if command -v ip >/dev/null; then ip link set lo up 2>/dev/null || true; fi
if python3 -c "import urllib.request; urllib.request.urlopen(\"https://pypi.org\", timeout=3)" 2>/dev/null \
   || "$PYTHON" -c "import urllib.request; urllib.request.urlopen(\"https://pypi.org\", timeout=3)" 2>/dev/null; then
  echo "network: reachable"
else
  echo "network: unreachable"
fi
"$1"/install.sh "$2"
cd "$3"
npx --no-install playwright test
'
"${clean_env[@]}" "${isolate[@]}" bash -c "$script" e2e "$bundle" "$work/env" "$root/frontend" \
  | tee "$results/e2e.log"
cp "$root/frontend/test-results/e2e-junit.xml" "$results/"
echo "Screenshots in $shots"
