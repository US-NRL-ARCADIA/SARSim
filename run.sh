#!/bin/sh
set -eu

ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$ROOT_DIR"

if command -v uv >/dev/null 2>&1; then
  exec uv run --frozen --no-dev sarsim "$@"
fi

# A piped installer cannot update its parent shell's PATH. Its project
# environment is already synced, so the installed entry point can run directly.
launcher="${UV_PROJECT_ENVIRONMENT:-.venv}/bin/sarsim"
if [ -x "$launcher" ]; then
  exec "$launcher" "$@"
fi

echo "SARSim is not installed in this environment. Run bash \"$ROOT_DIR/install.sh\" --install-dir \"$ROOT_DIR\", then retry." >&2
exit 1
