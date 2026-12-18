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

## Try it

1. Chat with the agent on **https://asi1.ai** (search for its handle) or via the
   Agentverse profile.
2. Say `status` — the God answers with your town's day, treasury, employment and
   stocks.
3. Say `build a church`, `build a random city`, or `next day` — the God executes
   immediately and reports what changed.

## Deployment & secrets

Deployed on **Agentverse hosting** via `avctl`:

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
- `dist/` — generated clean deployment folder (do not edit; run `build-agent.sh`)
- `build-agent.sh`, `agent.sh` — build and local run/test helpers
