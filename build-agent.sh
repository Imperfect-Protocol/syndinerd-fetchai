#!/usr/bin/env bash
# Assemble ./dist/ — the clean folder that gets deployed to Agentverse
# with `avctl hosting deploy`. Excludes dev-only files (tests,
# city_commander, handover notes). dist/ is gitignored.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"

# Secrets live in your shell (e.g. source ~/.syndinerd/set-vars.sh first);
# they are never stored in the source tree.
[ -f "$HOME/.syndinerd/set-vars.sh" ] && . "$HOME/.syndinerd/set-vars.sh"

rm -rf "$ROOT/dist"
mkdir -p "$ROOT/dist"

# Runtime files the hosted runner needs
cd "$ROOT/fetch-agent"
cp agent.py answer.py god_client.py llm_client.py fetch_users_ping.py normalise.py planner.py simulator.py town_loop.py env_config.py "$ROOT/dist/"
cp -R agent_runtime live_loop llm normalisation pairing placement planning simulation town "$ROOT/dist/"
cp docs/README.md "$ROOT/dist/README.md"
cp pyproject.toml "$ROOT/dist/"

# Build dist/.env from .env.example, overriding vars from the OS environment.
cp .env.example "$ROOT/dist/.env"
cd "$ROOT"
python3 - <<'EOF'
import os, re

path = "dist/.env"
out = []
for line in open(path):
    m = re.match(r"^([A-Z_]+)=", line)
    if m and m.group(1) in os.environ:
        # OS environment overrides the example default
        out.append(f"{m.group(1)}={os.environ[m.group(1)]}")
    else:
        out.append(line.rstrip("\n"))
open(path, "w").write("\n".join(out) + "\n")
EOF

# Minimal avctl agent config (empty address = deploy as a new hosted agent);
# once a deploy assigns the real address, keep that config in ~/.syndinerd/
# so rebuilds keep updating the same agent.
mkdir -p dist/.avctl
if [ -f "$HOME/.syndinerd/config.toml" ]; then
  cp "$HOME/.syndinerd/config.toml" dist/.avctl/config.toml
else
  cat > dist/.avctl/config.toml <<'EOF'
[agent]
  address = ""
  readme_path = "README.md"
  description = "SyndiNERD Artificial God agent for Merry Shipmas"
EOF
fi

echo "dist/ contents:"
ls -la dist
echo
echo "Deploy with:  cd dist && avctl hosting deploy"
