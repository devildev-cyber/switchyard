#!/usr/bin/env bash
# Run every static check and test suite. The frontend runs first so that the
# Python tests also check the built workbench. Exits non-zero on the first failure.
#   scripts/check.sh            Python and frontend
#   scripts/check.sh python     Python only
#   scripts/check.sh frontend   frontend only
#   scripts/check.sh e2e        build the release and run the end-to-end workflow
#                               against it, offline (scripts/e2e.sh)
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"
target="${1:-all}"

run() {
  printf '\n== %s\n' "$*"
  "$@"
}

if [[ "$target" == all || "$target" == frontend ]]; then
  if [[ -x "$root/.tools/node/bin/node" ]]; then
    export PATH="$root/.tools/node/bin:$PATH"
  fi
  command -v node >/dev/null || { echo "node not found; run scripts/install-node.sh" >&2; exit 2; }
  pushd "$root/frontend" >/dev/null
  [[ -d node_modules ]] || run npm ci --no-audit --no-fund
  run npm run typecheck
  run npm run lint
  run npm test
  run npm run build
  popd >/dev/null
fi

if [[ "$target" == all || "$target" == python ]]; then
  run uv sync --locked --quiet
  run uv run ruff check src tests scripts
  run uv run ruff format --check src tests scripts
  run uv run mypy
  run uv run pytest -q
fi

if [[ "$target" == e2e ]]; then
  run "$root/scripts/e2e.sh"
fi

printf '\nAll checks passed.\n'
