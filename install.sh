#!/usr/bin/env bash
set -Eeuo pipefail

REPOSITORY_URL="${SARSIM_REPO_URL:-https://github.com/US-NRL-ARCADIA/SARSim.git}"
REPOSITORY_REF="${SARSIM_REF:-}"
INSTALL_DIR="${SARSIM_INSTALL_DIR:-}"

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
say() { printf '\n==> %s\n' "$*"; }

usage() {
  cat <<'EOF'
Install SARSim with uv (the only dependency manager used by this project).

Usage: bash install.sh [--install-dir PATH] [--repo URL] [--ref BRANCH_OR_TAG]
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --install-dir) [ "$#" -ge 2 ] || die "--install-dir requires a path"; INSTALL_DIR="$2"; shift 2 ;;
    --repo) [ "$#" -ge 2 ] || die "--repo requires a URL"; REPOSITORY_URL="$2"; shift 2 ;;
    --ref) [ "$#" -ge 2 ] || die "--ref requires a value"; REPOSITORY_REF="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) die "Unknown option: $1" ;;
  esac
done

[ "$(id -u)" -ne 0 ] || die "Do not run this installer with sudo."

is_checkout() {
  [ -f "$1/pyproject.toml" ] && [ -f "$1/src/ui/index.html" ] &&
    grep -q 'name = "sarsim"' "$1/pyproject.toml"
}

if [ -z "$INSTALL_DIR" ]; then
  if is_checkout "$PWD" || [ -z "$(ls -A "$PWD" 2>/dev/null)" ]; then
    INSTALL_DIR="$PWD"
  else
    INSTALL_DIR="$PWD/SARSim"
  fi
fi

find_uv() {
  command -v uv 2>/dev/null && return
  local dir
  for dir in "${UV_UNMANAGED_INSTALL:-}" "${UV_INSTALL_DIR:-}" "${XDG_BIN_HOME:-}" "$HOME/.local/bin" "$HOME/.cargo/bin"; do
    if [ -n "$dir" ] && [ -x "$dir/uv" ] && [ -f "$dir/uv" ]; then
      printf '%s\n' "$dir/uv"
      return
    fi
  done
  return 1
}

if ! uv_bin=$(find_uv); then
  command -v curl >/dev/null 2>&1 || die "curl is required to install uv"
  say "Installing uv"
  curl -LsSf https://astral.sh/uv/install.sh | sh
  uv_bin=$(find_uv) || die "Could not locate uv after installation. Add its bin directory to PATH and retry."
fi

if ! is_checkout "$INSTALL_DIR"; then
  command -v git >/dev/null 2>&1 || die "Git is required to clone SARSim"
  [ ! -e "$INSTALL_DIR" ] || [ -z "$(ls -A "$INSTALL_DIR" 2>/dev/null)" ] ||
    die "$INSTALL_DIR exists and is not an empty SARSim checkout"
  say "Cloning SARSim"
  if [ -n "$REPOSITORY_REF" ]; then
    git clone --branch "$REPOSITORY_REF" --single-branch "$REPOSITORY_URL" "$INSTALL_DIR"
  else
    git clone "$REPOSITORY_URL" "$INSTALL_DIR"
  fi
fi

say "Installing Python 3.12 and locked dependencies with uv"
cd "$INSTALL_DIR"
unset VIRTUAL_ENV
"$uv_bin" sync --frozen --no-dev --python 3.12

say "Verifying SARSim"
"$uv_bin" run --frozen --no-dev python -c 'import fastapi, gymnasium, numpy, src.core.engine'

cat <<EOF

SARSim is ready in $INSTALL_DIR

Start it with:
  cd "$INSTALL_DIR"
  ./run.sh

Then open the SARSim Studio URL printed by the launcher.
EOF
