#!/usr/bin/env bash
# Assemble ./wasmer-bundle/ — the folder deployed to Wasmer Edge with
# `wasmer deploy`. Contains the shared agent modules, the Wasmer entry
# (wasmer_main.py) and the app manifest. No Agentverse-only files.
#
# Agentverse builds go to ./dist/ via build-agent.sh — the two never mix.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"

[ -f "$HOME/.syndinerd/set-vars.sh" ] && . "$HOME/.syndinerd/set-vars.sh"

rm -rf "$ROOT/wasmer-bundle"
mkdir -p "$ROOT/wasmer-bundle"

# Shared agent modules (identical sources as the Agentverse build)
cd "$ROOT/fetch-agent"
cp agent.py answer.py god_client.py llm_client.py fetch_users_ping.py normalise.py planner.py simulator.py town_loop.py env_config.py "$ROOT/wasmer-bundle/"
cp -R agent_runtime live_loop llm normalisation pairing placement planning simulation town "$ROOT/wasmer-bundle/"

# Wasmer entry point (Custom mode + admin REST + inspector wiring)
cp "$ROOT/wasmer-agent/wasmer_main.py" "$ROOT/wasmer-bundle/"

# App manifest: wasmer.toml maps /app to this folder, main-args runs wasmer_main.py
cp "$ROOT/wasmer.toml" "$ROOT/wasmer-bundle/"
cp "$ROOT/app.yaml" "$ROOT/wasmer-bundle/"

# Runtime secrets: .env from .env.example, overriding vars from the OS environment.
cp .env.example "$ROOT/wasmer-bundle/.env"
cd "$ROOT"
python3 - <<'EOF'
import os, re

path = "wasmer-bundle/.env"
out = []
for line in open(path):
    m = re.match(r"^([A-Z_]+)=", line)
    if m and m.group(1) in os.environ:
        out.append(f"{m.group(1)}={os.environ[m.group(1)]}")
    else:
        out.append(line.rstrip("\n"))
open(path, "w").write("\n".join(out) + "\n")
EOF

echo "wasmer-bundle/ contents:"
ls -la wasmer-bundle
echo
echo "Deploy with:  cd wasmer-bundle && wasmer deploy --non-interactive --publish-package"
