#!/usr/bin/env bash
# Build the release: the workbench, the wheel and the offline bundle.
#
#   scripts/package.sh            writes dist/release/
#
# The bundle is for the platform this runs on (its dependencies include
# compiled wheels); run it on each platform a bundle is needed for. Building
# needs the network to fetch dependencies; installing the bundle does not.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"
out="$root/dist/release"
python="${PYTHON:-python3.12}"

step() { printf '\n== %s\n' "$*"; }

version="$(uv run --frozen python -c 'import switchyard; print(switchyard.__version__)')"
platform="$("$python" -c 'import sysconfig; print(sysconfig.get_platform().replace("-", "_").replace(".", "_"))')"
name="switchyard-$version-$platform"
bundle="$out/$name"

step "workbench"
if [[ -x "$root/.tools/node/bin/node" ]]; then
  export PATH="$root/.tools/node/bin:$PATH"
fi
command -v node >/dev/null || { echo "node not found; run scripts/install-node.sh" >&2; exit 2; }
(cd frontend && { [[ -d node_modules ]] || npm ci --no-audit --no-fund; } && npm run build)
[[ -f src/switchyard/web/dist/index.html ]] || { echo "the workbench was not built" >&2; exit 1; }

step "wheel"
rm -rf "$bundle" "$out/$name.tar.gz"
mkdir -p "$bundle/wheelhouse"
staging="$(mktemp -d)"
trap 'rm -rf "$staging"' EXIT
uv build --wheel --out-dir "$staging" --quiet
cp "$staging/switchyard-$version-py3-none-any.whl" "$bundle/"
wheel="$bundle/switchyard-$version-py3-none-any.whl"
"$python" - "$wheel" <<'PY'
import sys, zipfile
names = zipfile.ZipFile(sys.argv[1]).namelist()
assert "switchyard/web/dist/index.html" in names, "the wheel lacks the workbench"
assert any(n.startswith("switchyard/web/dist/assets/") for n in names), "the wheel lacks the assets"
PY

step "dependencies"
uv export --frozen --no-dev --no-emit-project --format requirements-txt --quiet >"$bundle/requirements.txt"
"$python" -m venv "$out/.pip"
"$out/.pip/bin/python" -m pip download --quiet --disable-pip-version-check --only-binary=:all: \
  --require-hashes -r "$bundle/requirements.txt" -d "$bundle/wheelhouse"
rm -rf "$out/.pip"

step "bundle"
cp packaging/install.sh "$bundle/"
sed -e "s/@VERSION@/$version/g" -e "s/@PLATFORM@/$platform/g" packaging/README.txt >"$bundle/README.txt"
(cd "$bundle" && find . -type f ! -name SHA256SUMS | sort | sed 's|^\./||' | xargs sha256sum >SHA256SUMS)
tar -C "$out" --sort=name --owner=0 --group=0 --numeric-owner --mtime="@0" -czf "$out/$name.tar.gz" "$name"
(cd "$out" && sha256sum "$name.tar.gz" >"$name.tar.gz.sha256")

printf '\nBuilt %s\n' "$out/$name.tar.gz"
