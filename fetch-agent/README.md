# Fetch.ai Agentverse Starter (`fetch-agent/`)

Minimal Python uAgents / Agentverse starter for the **Get your agent hired** challenge.

This agent is a **proxy/voice for the SyndiNERD Artificial God**: it forwards chat commands to the SyndiNERD God HTTP API (`/agent`) and returns the God's deterministic reply. It does **not** compute economy numbers locally.

The starter acknowledges Chat Protocol messages immediately, enforces a 15-second reply deadline with a clean fallback, pairs each sender to a town with `@syndinerd join 0x…` (validated against the God's identity endpoint; `join`/`leave`/`whoami` are agent-local commands), and sends a non-blocking server-side telemetry ping with a project-keyed `hashed_person_id` only on real user text turns (never on empty session control frames and never sending raw agent addresses).

## Registration checklist

- [ ] Copy `.env.example` to `.env`, generate a unique `AGENT_SEED` (`python3 -c "import secrets; print(secrets.token_hex(24))"`), and set `SYNDINERD_AGENT_URL` + `SYNDINERD_API_KEY` (`SYNDINERD_CODE` is an optional single-town fallback).
- [ ] Run `python3 register_stub.py` to print your `agent1q...` address and canonical Agentverse profile URL.
- [ ] Start `python3 agent.py`, open the **Agent Inspector** URL printed in your terminal, and click **Connect -> Mailbox** with [Chat Protocol enabled](https://docs.agentverse.ai/documentation/getting-started/enable-chat-protocol).
- [ ] Add a clear **Agentverse Profile README / description** so ASI:One discovers and indexes your agent early.
- [ ] Test a live query in the Inspector or [ASI:One](https://asi1.ai) (use your direct `agent1q...` address first if your `@handle` is still indexing) and confirm a `<15s` reply.
- [ ] Paste your public Agentverse profile URL (`https://agentverse.ai/agents/details/<address>/profile`) in `app.merryshipmas.com/ms/build`, then click **Connect your app** to copy `MS_PROJECT_ID` and `MS_INGEST_KEY` into `.env`.

## SyndiNERD wiring

- The agent calls `POST $SYNDINERD_AGENT_URL/agent` with header `Authorization: Bearer $SYNDINERD_API_KEY` and JSON `{ "code": "<0x...>", "command": "<text>" }`.
- The town code is a capability (the 0x… code from the SyndiNERD console). Players bind themselves in chat: `@syndinerd join 0x…`. Unpaired senders are told to pair before any game command runs; there is no default town.
- The agent never logs the API key or full code, and never computes economy numbers. The God (Convex) is the only authority.

> **Keep your agent online for peer tests and judging:** A local `AGENT_MAILBOX=true` process stops replying when your laptop sleeps. The SyndiNERD deployment runs on **Wasmer Edge** in Agentverse Custom mode (see [docs/README.md](docs/README.md#wasmer-edge-deployment-how-to)); you can also deploy to Railway, Render, Fly.io, or Agentverse Hosted.

## Wasmer Edge deployment (HOW TO)

The live agent is `sadhbh-c0d3/syndinerd-agent` on Wasmer Edge at
`https://syndinerd-agent.imperfectprotocol.ie` (Agentverse **Custom**
connection, endpoint `/submit`, no mailbox polling). It runs on the
`sadhbh-c0d3/fetch-agent` WASIX runtime package (source: `../wasmer-agent/`,
current `0.1.8`).

```bash
# 1. Publish the runtime package (only when wasmer-agent/ changed; bump version first)
cd ../wasmer-agent && ./build.sh && wasmer publish

# 2. Point root wasmer.toml at the new runtime version + bump app version
#    "sadhbh-c0d3/fetch-agent" = "=0.1.8"

# 3. Assemble wasmer-bundle/ and deploy the app (from the repo root)
./build-wasmer.sh
cd wasmer-bundle && wasmer deploy --non-interactive --publish-package

# 4. Verify / control
./syndinerd_wasmer.sh status
./syndinerd_wasmer.sh info
./syndinerd_wasmer.sh ready
ADMIN_APIKEY=... ./syndinerd_wasmer.sh stop|start
```

**Cloudflare DNS setup** (for `syndinerd-agent.imperfectprotocol.ie`):
create a **CNAME** record `syndinerd-agent` → Wasmer app permalink (from
`wasmer app get sadhbh-c0d3/syndinerd-agent`, currently
`vgh0i6t5p3v3.id.wasmer.app`), **Proxy status: DNS only (grey cloud)**,
TTL Auto. Wasmer Edge terminates TLS. If you turn the orange-cloud proxy on,
use SSL/TLS **Full (strict)** and exempt `/submit`, `/connect`,
`/disconnect`, `/agent_info`, `/admin/*`, `/`, `/inspector` from WAF/bot
challenges and caching. Then open the Inspector URL from
`./syndinerd_wasmer.sh inspector` → **Connect → Custom** →
`https://syndinerd-agent.imperfectprotocol.ie/submit`.

Full step-by-step instructions (runtime package build/publish, app deploy,
Cloudflare, Agentverse Custom connect, admin endpoints, env vars) are in
[docs/README.md](docs/README.md#wasmer-edge-deployment-how-to).

## Quickstart

```bash
cp .env.example .env
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 1. Generate a unique AGENT_SEED and add it to .env
python3 -c "import secrets; print(secrets.token_hex(24))"

# 2. Print your address, profile URL, and readiness card
python3 register_stub.py

# 3. Test the reply locally without starting uAgents or recording telemetry
# (needs SYNDINERD_AGENT_URL + SYNDINERD_API_KEY + SYNDINERD_CODE in env)
python3 agent.py --local-test "status"

# 4. Run the Agentverse uAgent
python3 agent.py
```

## Verify with automated smoke test

```bash
python3 -m py_compile agent.py fetch_users_ping.py god_client.py llm_client.py register_stub.py test_smoke.py
python3 test_smoke.py
```

## Ship v2 with Builder MCP and Day-7 Graduation

Once your agent is live, copy [`../ai-system/`](../ai-system/) (`AGENTS.md`, `PLAN.md`, `SHIP-LOG.md`, `NEXT-30-DAYS.md`, `.agents/skills/`) into your project root and connect the Merry Shipmas Builder MCP from `/ms/build` so your coding agent logs versions and generates your Day-7 `NEXT-30-DAYS.md` plan.

Need help? Ask in `#help-fetch` at [merryshipmas.com/chat](https://merryshipmas.com/chat).

---

Copyright (c) 2026 NERDCONF and Sadhbh Code and Imperfect Protocol
