#!/bin/sh
# Install Switchyard from this bundle. Needs Python 3.12 and no network access.
#
#   ./install.sh [TARGET_DIR]      default: ./switchyard-env next to this script
#   PYTHON=/path/to/python3.12 ./install.sh
set -eu

here=$(cd "$(dirname "$0")" && pwd)
target=${1:-"$here/switchyard-env"}
python=${PYTHON:-python3.12}

if ! "$python" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))' 2>/dev/null; then
  echo "install.sh: Python 3.12 is required; set PYTHON to its path" >&2
  exit 2
fi

export PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_INPUT=1
"$python" -m venv "$target"
# Dependencies: only the wheels in this bundle, each checked against its hash.
"$target/bin/python" -m pip install --quiet --no-index --find-links "$here/wheelhouse" \
  --only-binary=:all: --require-hashes -r "$here/requirements.txt"
"$target/bin/python" -m pip install --quiet --no-index --no-deps "$here"/switchyard-*.whl
"$target/bin/switchyard" --version

echo "Installed into $target"
echo "Start the workbench with: $target/bin/switchyard serve plan.sqlite"
