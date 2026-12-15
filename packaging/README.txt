Switchyard @VERSION@ offline bundle (@PLATFORM@)
================================================

Switchyard is an offline railway timetable analysis and disruption recovery
workbench. This bundle installs it without network access.

Contents
  switchyard-@VERSION@-py3-none-any.whl   the application, workbench included
  wheelhouse/                             the dependencies, as prebuilt wheels
  requirements.txt                        the exact dependency versions and hashes
  install.sh                              the installer
  SHA256SUMS                              checksums of the files above

Requirements
  Python 3.12 on @PLATFORM@, and a current web browser. Nothing else: no
  Node.js, no containers, no network.

Install
  ./install.sh                  installs into ./switchyard-env
  ./install.sh /opt/switchyard  installs elsewhere
  PYTHON=/path/to/python3.12 ./install.sh

Run
  switchyard-env/bin/switchyard serve plan.sqlite

  The workbench opens in the browser at http://127.0.0.1:8765/ (use --port to
  change it, --no-browser to open it yourself). Plans are kept in the store
  file, here plan.sqlite; stop the server with Ctrl+C and start it again on
  the same file to continue.

Command line
  switchyard --help             validation, edits, exports and the store

Documentation: docs/ in the source archive, starting with docs/user-guide.md.
