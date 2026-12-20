# SyndiNERD — The Artificial God and The Flock

A Fetch.ai agent for the **SyndiNERD** game, built for the Merry Shipmas hackathon
(challenges: fetch-hired, nebius-open).

## What is SyndiNERD?

SyndiNERD is a peer-to-peer city game built around the **Artificial God** concept
(see the *Artificial God — An Artificial Civilisation Stack* white paper):
instead of an AI playing inside a human-designed world, an autonomous intelligence
**creates and runs the world itself** — it plans terrain, founds a town, builds
houses, markets, churches and harbours, settles inhabitants, and then has to
**pay for it all**: every day of simulated life costs credits, roads cost upkeep,
inhabitants demand fish, markets must sell.

The human does not configure the civilisation. You **talk to your God**, negotiate
what gets built, and watch a real deterministic economy answer back.

## The product, in three parts

### 1. UX — the world you can see

**[syndinerd.imperfectprotocol.ie](https://syndinerd.imperfectprotocol.ie?code=0x33fe36d7f99bfcac)**

A fullscreen WebGPU isometric city. Procedural terrain, a 48×48 claim grid,
multi-tile buildings with rotations, roads that find their own way, boats on the
water. Every player founds a town with a secret pairing code — the code *is* the
town's identity and its ownership proof. You chat with the Artificial God right in
the app, and every accepted command changes the world in front of you.

### 2. Backend — the God's brain on Convex

A multi-tenant authoritative backend. The entire economy — the deterministic
`god.ts` engine — runs inside Convex mutations: day advance, credits, food,
employment, building placement rules, terrain heightmap cuts. Nothing about the
economy is computed client-side or agent-side; the God in Convex is the single
source of truth. One town per player, capability secured by the pairing code and
a shared API key for the agent bridge.

Agent-facing HTTP API (fail-closed, `Bearer` auth):

- `POST /agent` — send a natural-language or game command to the God
- `GET /agent/state?code=…` — full city state (buildings, people, tiles, pending proposals)
- `GET /agent/identity?code=…` — town identity summary

### 3. This agent — the God's voice on Fetch.ai

This uAgent (Chat Protocol, mailbox mode) is the **player's representative** in
ASI:One. It does not simulate anything itself — it forwards your chat to the
Convex God, relays the God's authoritative reply back, and keeps its own opinions
out of the ledger. Chat `build a church` here, and a church appears in your town
at https://syndinerd.imperfectprotocol.ie.

Responsibilities:

- **Proxy, never authority** — all economy decisions live in Convex; the agent is
  a voice and an error-tolerant front door.
- **15-second SLA** — immediate `ChatAcknowledgement`, hard deadline with a
  structured fallback reply, so ASI:One never sees a hang.
- **Natural-language commands** — an LLM (Nebius Token Factory) translates chat
  into game commands; when no LLM key is configured, a stub keeps the agent alive.
- **Per-sender town binding** — a sender can bind their town code once in chat;
  the agent never prints or stores secrets.
- **Shipmas telemetry** — anonymous, hashed user pings to the Merry Shipmas
  ingest endpoint (`X-MS-Ingest-Key`), on real messages only.

Local commands (handled inside the agent, never proxied to the God or LLM):

- `self check` — liveness/health probe that stays entirely inside the agent
  (no God, no LLM, no network, no telemetry): confirms the agent is alive and
  reports time, uptime, whether the God/LLM are configured, pairing status and
  pending-plan status. Works before pairing and even when unconfigured.
- `self check nebius` — plain self check plus a live Nebius probe: asks the
  LLM to say hello; times out after 15s and reports **service unavailable**.
- `self check app` — plain self check plus a GET ping to the app's agent door
  (`SYNDINERD_AGENT_URL/agent/identity`, using the paired code when present);
  times out after 15s and reports **service unavailable**.
- `join 0x…` — bind a town code; `whoami` — show the bound town (abbreviated
  code only); `leave` — unbind.

Admin REST endpoints on the uAgent's HTTP server (for the Wasmer deployment):

- `POST /admin/stop` — disconnect the mailbox client (cancels its polling
  loop) and mark the agent inactive; returns `{"status": "stopped",
  "mailbox": "disconnected"}` (or `already_stopped`).
- `POST /admin/start` — reconnect the mailbox client and mark the agent
  active; returns `{"status": "started", "mailbox": "connected"}` (or
  `already_started`).
- Both accept an optional JSON body `{"apikey": "..."}` (or `{"token":
  "..."}`); set `ADMIN_APIKEY` in the environment (never in `.env`) to
  require it (otherwise unauthenticated). From the repo root:
  `ADMIN_APIKEY=... ./syndinerd_wasmer.sh start|stop`.
- `AGENT_PUBLIC_URL` — base public URL used for Custom mode (`/submit` is
  appended) and the logged Agentverse inspector link. Required for Custom
  mode under WASIX (no default is baked into the runtime; the app's
  `wasmer.toml` sets it to
  `https://syndinerd-agent.imperfectprotocol.ie`).
- `AGENT_CUSTOM_ENDPOINT` — explicit full `/submit` endpoint override.
- `AGENT_CONNECTION=mailbox|proxy` — disable Custom mode; outside WASIX
  Custom mode is opt-in with `AGENT_CONNECTION=custom`.

## Try it

1. Chat with the agent on **https://asi1.ai** (search for its handle) or via the
   Agentverse profile.
2. Say `status` — the God answers with your town's day, treasury, employment and
   stocks.
3. Say `build a church`, `build a random city`, or `next day` — the God executes
   immediately and reports what changed.

## Deployment & secrets

### Wasmer Edge deployment (HOW TO)

The live agent runs on **Wasmer Edge** in Agentverse **Custom** connection
mode (public endpoint `https://syndinerd-agent.imperfectprotocol.ie/submit`,
no mailbox polling).

**Runtime package (`sadhbh-c0d3/fetch-agent`, current `0.1.8`)** — a
universal Python 3.13 WASIX runtime with `uagents`, `uagents-core`,
`python-dotenv`, a `grpc` stub and `vendor/wasmer_agent.py` (Custom mode,
admin REST endpoints, health/inspector endpoints, remote `/connect` patch).
It contains no app code. Source lives in `../wasmer-agent/`.

1. **Rebuild + publish the runtime package** (only when `wasmer-agent/`
   changed):

   ```bash
   cd ../wasmer-agent
   # bump version in wasmer-agent/wasmer.toml first
   ./build.sh
   wasmer publish
   wasmer package get sadhbh-c0d3/fetch-agent
   ```

2. **Point the app at the latest runtime** in root `wasmer.toml`:

   ```toml
   [package]
   name = "sadhbh-c0d3/syndinerd-agent"
   version = "0.1.18"          # bump for every deploy

   [dependencies]
   "sadhbh-c0d3/fetch-agent" = "=0.1.8"
   ```

3. **Assemble `wasmer-bundle/`** from the repo root. `build-wasmer.sh`
   copies the agent source, `wasmer_main.py`, `wasmer.toml`, `app.yaml` and
   `.env` (from the OS environment / `~/.syndinerd/set-vars.sh`) into
   `wasmer-bundle/`:

   ```bash
   ./build-wasmer.sh
   ```

   Required runtime secrets (injected from the OS env, never committed):
   `AGENT_SEED`, `SYNDINERD_AGENT_URL`, `SYNDINERD_API_KEY`; optional
   `NEBIUS_API_KEY` / `NEBIUS_MODEL_ID`, `MS_PROJECT_ID` / `MS_INGEST_KEY`.
   `ADMIN_APIKEY` is **never** placed in `.env`; it is supplied only at
   request time in the shell environment.

4. **Deploy the app**:

   ```bash
   cd wasmer-bundle
   wasmer deploy --non-interactive --publish-package
   wasmer app get sadhbh-c0d3/syndinerd-agent
   ```

5. **Custom domain + Cloudflare DNS setup** (`syndinerd-agent.imperfectprotocol.ie`):
   - Confirm the domain is attached to the Wasmer app (`aliases` / `domains`
     in `wasmer app get sadhbh-c0d3/syndinerd-agent`).
   - In **Cloudflare → imperfectprotocol.ie → DNS → Records**, create/verify:
     - **Type:** `CNAME`
     - **Name:** `syndinerd-agent`
     - **Target:** Wasmer app permalink from `wasmer app get` (currently
       `vgh0i6t5p3v3.id.wasmer.app`)
     - **Proxy status:** **DNS only** (grey cloud) — the live setup. Wasmer
       Edge terminates TLS and serves the uAgents endpoints directly. Do not
       use `syndinerd-agent.wasmer.app`; that hostname is not assigned to
       this app.
     - **TTL:** Auto.
   - Verify:

     ```bash
     dig +short syndinerd-agent.imperfectprotocol.ie CNAME
     curl -sS https://syndinerd-agent.imperfectprotocol.ie/
     curl -sS https://syndinerd-agent.imperfectprotocol.ie/agent_info
     ```

   - **If Cloudflare proxy (orange cloud) is enabled:** set SSL/TLS to
     **Full (strict)**, preserve Host/SNI, do not cache API paths, and
     exempt `/submit`, `/connect`, `/disconnect`, `/agent_info`,
     `/admin/*`, `/`, `/inspector` from WAF Managed Challenges, Bot
     Fight / Super Bot Fight Mode and rate limiting. Agentverse Inspector
     POSTs `/connect` from the browser and ASI:One POSTs `/submit`; both
     must reach Wasmer unmodified. DNS-only avoids these issues.

6. **Connect Agentverse (Custom mode)**:
   - Open the Inspector URL from `GET /inspector` (or `./syndinerd_wasmer.sh inspector`).
   - Choose **Connect → Custom** and enter
     `https://syndinerd-agent.imperfectprotocol.ie/submit`.
   - Confirm `GET /agent_info` reports `"agent_type": "custom"` and the
     `/submit` endpoint.

7. **Control and verify** from the repo root:

   ```bash
   ./syndinerd_wasmer.sh status      # GET / health + agent address + inspector URL
   ./syndinerd_wasmer.sh info        # GET /agent_info
   ./syndinerd_wasmer.sh inspector   # print Agentverse inspector URL
   ./syndinerd_wasmer.sh ready       # HEAD /submit readiness probe
   ADMIN_APIKEY=... ./syndinerd_wasmer.sh stop
   ADMIN_APIKEY=... ./syndinerd_wasmer.sh start
   ```

   `ADMIN_APIKEY` is read from the shell environment only (never `.env`).
   Override the base URL with `SYNDINERD_WASMER_URL`.

### Agentverse hosting (legacy avctl flow)

```bash
./build-agent.sh        # assembles dist/ from fetch-agent/ (source of truth)
cd dist && avctl hosting deploy
avctl hosting logs -f   # watch the hosted agent boot
```

Secrets (`SYNDINERD_API_KEY`, `SYNDINERD_CODE`, `MS_PROJECT_ID`, `MS_INGEST_KEY`,
LLM keys) are injected at build time from the OS environment — they are never
committed to the repository, and `dist/` is gitignored.

## Repository map

- `fetch-agent/` — agent source (this component's source of truth)
- `wasmer-agent/` — `sadhbh-c0d3/fetch-agent` runtime package source
- `wasmer.toml`, `app.yaml`, `syndinerd_wasmer.sh` — Wasmer Edge app manifest + control script
- `dist/` — generated clean deployment folder (do not edit; run `build-agent.sh` / `make build`)
- `build-agent.sh`, `agent.sh` — build and local run/test helpers

---

Copyright (c) 2026 NERDCONF and Sadhbh Code and Imperfect Protocol
