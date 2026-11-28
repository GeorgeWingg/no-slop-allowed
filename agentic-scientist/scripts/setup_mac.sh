#!/usr/bin/env bash
# One-time setup for running the fork natively on macOS (no Docker).
set -euo pipefail
cd "$(dirname "$0")/.."

if (( BASH_VERSINFO[0] < 4 )); then
  echo "bash 4+ is required on PATH (macOS ships 3.2). Run: brew install bash" >&2
  exit 1
fi
command -v uv >/dev/null || { echo "uv is required: https://docs.astral.sh/uv/" >&2; exit 1; }
command -v claude >/dev/null || echo "warning: claude CLI not found; install Claude Code or pick another agent" >&2

uv sync --no-dev

# Headless CLI at the commit upstream pins. `npx git+https` fails on npm 10, so build it locally.
pin="$(sed -n 's/^HEADLESS_NPX_SPEC=.*#\([0-9a-f]\{40\}\)"$/\1/p' src/scripts/lib/container_agent.sh)"
if [ ! -x .headless/dist/cli.js ] || [ "$(git -C .headless rev-parse HEAD 2>/dev/null)" != "$pin" ]; then
  rm -rf .headless
  git clone -q --filter=blob:none https://github.com/RobertTLange/headless-cli.git .headless
  git -C .headless checkout -q --detach "$pin"
  npm ci --ignore-scripts --prefix .headless >/dev/null
  npm run build --prefix .headless >/dev/null
  chmod +x .headless/dist/cli.js
fi
.headless/dist/cli.js --version
echo "ready: run ./agsci from the repo root"
