# Merry Shipmas Starter (`shipmas-starter`)

Go from zero to a live, testable product in under 15 minutes.

Each folder in this repo is independent. Choose a starter and copy that folder's `.env.example` to `.env`.
See [Merry Shipmas](https://app.merryshipmas.com) for live event rules, prizes, and deadlines (`Sat 19 Dec 23:59 PT` / `Sun 20 Dec 07:59 UTC`).

> **Building in v0, Bolt, Replit, or no-code without Git?** You do not need to clone this repo. Open `app.merryshipmas.com/ms/build`, save your deployed URL, click **Connect your app**, and paste the 1-line `/u.js` tag or AI prompt straight into your browser tool.

## What is inside

| Folder | What it gives you | Best for |
| --- | --- | --- |
| [`ai-system/`](./ai-system/) | Open-standard AI Machine (`AGENTS.md`, `PLAN.md`, `SHIP-LOG.md`, `NEXT-30-DAYS.md`, `.agents/skills/`) and Builder MCP setup | Every builder (Open build, Linq, Fetch.ai) |
| [`fetch-agent/`](./fetch-agent/) | Python uAgents / Agentverse starter with 15s reply SLA, multi-turn memory, Nebius + OpenAI fallback, registration helper, and telemetry | Fetch.ai (`Get your agent hired`) |
| [`nebius-open/`](./nebius-open/) | TypeScript / Next.js + Python OpenAI-SDK drop-in adapter for Nebius Token Factory (`NEBIUS_MODEL_ID` from env) + runtime model/latency badge | Nebius (`Run it on open models`) |

> **Building for Linq (`One Text Away`)?** Use Linq's official docs and tools directly (no separate starter folder needed): see [Linq Official Docs & 3-Stage Path](#linq-official-docs--3-stage-path) below.

## 1-minute setup

```bash
git clone https://github.com/nerdconf/shipmas-starter.git
cd shipmas-starter
# Then cd into your chosen starter folder and copy its .env.example to .env
```

Need help? Join the official event chat at [merryshipmas.com/chat](https://merryshipmas.com/chat): `#help`, `#help-linq`, `#help-fetch`, `#help-nebius`, or `#help-shelled`.

---

## Linq Official Docs & 3-Stage Path

For **One Text Away**, build straight from Linq's official documentation and developer stack:

- **Official iMessage docs for your coding agent (`llms.txt`):** [docs.linqapp.com/channel/imessage/llms.txt](https://docs.linqapp.com/channel/imessage/llms.txt)
- **Official AI Agent plugin (`linq-ai`):** [github.com/linq-team/linq-ai](https://github.com/linq-team/linq-ai)
- **Official CLI (`@linqapp/cli`):** [npmjs.com/package/@linqapp/cli](https://www.npmjs.com/package/@linqapp/cli) (`npx @linqapp/cli`)
- **Official Merry Shipmas Sandbox signup:** [linqapp.com/s/events/merry-shipmas](https://linqapp.com/s/events/merry-shipmas) (extended event access runs **Dec 11, 2026 through Jan 1, 2027 PT**)

Follow the 3-stage Linq path:
1. **Prototype and debug locally** with `@linqapp/cli`, the official `linq-ai` plugin, and `llms.txt` (you can prototype from a computer without an iPhone).
2. **Claim your Merry Shipmas Sandbox number** at [linqapp.com/s/events/merry-shipmas](https://linqapp.com/s/events/merry-shipmas) (live through **Jan 1, 2027 PT**, covering the full sprint and Dec 21 to Dec 23 judging). Include a one-tap `sms:+1...?&body=START` button on your companion page so testers text first (avoids Error 2008) and wire hashed user telemetry from `/ms/build` -> **Connect your app**.
3. **Past sandbox limits:** graduate to a paid Linq plan that keeps your exact same phone number.

For submission before **Sat 19 Dec 23:59 PT (Sun 20 Dec 07:59 UTC)**, the Linq prize requires a **working iMessage integration** and an open public companion page. A **demo video (up to 60 seconds) is optional** (no real iPhone recording required, since the extended Sandbox stays live through judging). Help: `#help-linq` at [merryshipmas.com/chat](https://merryshipmas.com/chat).

---

## Fetch Agentverse Agent

Register your agent on Agentverse early so you have time to check its discovery and replies in ASI:One:

```bash
cd fetch-agent
cp .env.example .env
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# Generate a unique AGENT_SEED and add it to .env:
python3 -c "import secrets; print(secrets.token_hex(24))"
python3 register_stub.py
python3 agent.py
```

What is wired out of the box:
- A 15-second reply timeout by default, with a clean fallback message.
- Nebius Token Factory primary backend with automatic OpenAI (`OPENAI_API_KEY`) fallback.
- Bounded per-sender multi-turn memory for ASI:One follow-ups.
- Background telemetry that hashes the sender server-side on real text turns only.

See [`fetch-agent/README.md`](./fetch-agent/README.md) for the Agent Inspector + Mailbox registration checklist.

**Wasmer Edge deployment (live):** `https://syndinerd-agent.imperfectprotocol.ie` runs the `sadhbh-c0d3/fetch-agent` WASIX runtime package in Agentverse Custom mode (`/submit`). See [`fetch-agent/docs/README.md`](./fetch-agent/docs/README.md#wasmer-edge-deployment-how-to) for runtime build/publish, app deploy, Cloudflare DNS setup (CNAME DNS-only), Agentverse Custom connect, admin endpoints, and verification commands.

---

## Nebius Token Factory

`fetch-agent/` uses Nebius Token Factory as its default OpenAI-compatible inference backend, or you can copy `nebius-open/ts/` (`nebius.ts`, `badge-helper.ts`, `NebiusModelBadge.tsx`) or `nebius-open/python/` directly into any existing Next.js, React, Linq, or Python app.

1. Set `NEBIUS_API_KEY` and `NEBIUS_MODEL_ID` in `.env` using an active model ID from the live Nebius Token Factory catalog. Do not hardcode retired model names.
2. Keep `nebius.ts` server-side (Route Handler / Server Action) and render `<NebiusModelBadge />` (React) or the JSON telemetry helper in your UI so judges see live model ID and latency in milliseconds.

See [`nebius-open/README.md`](./nebius-open/README.md) for Next.js App Router, TypeScript, and Python examples.

---

## Unified Merry Shipmas Telemetry

Every project separates outside users from peer testers automatically. Save your live production URL on `app.merryshipmas.com/ms/build` and click **Connect your app** for prefilled snippets and a live **Waiting for first ping... -> Connected · live** indicator:

1. **Web apps and companion pages (1 line in `<head>`, zero secret keys):**
   ```html
   <script defer src="https://app.merryshipmas.com/u.js" data-project="your-project-slug"></script>
   ```
   `/u.js` checks `Origin` against the live URL saved on `/ms/build` (verify in an incognito window on your deployed URL, not localhost or preview iframes).

2. **Linq iMessage agents (Node.js 20+, server-side HMAC):**
   ```js
   import { createHmac } from "node:crypto";
   const digest = createHmac("sha256", process.env.MS_INGEST_KEY)
     .update(`${process.env.MS_PROJECT_ID}:linq:${sender}`).digest("hex");
   await fetch("https://app.merryshipmas.com/api/v1/public/users", {
     method: "POST",
     headers: { "Content-Type": "application/json", "X-MS-Ingest-Key": process.env.MS_INGEST_KEY },
     body: JSON.stringify({ project_id: process.env.MS_PROJECT_ID, channel: "linq", hashed_person_id: `u_${digest.slice(0, 24)}` }),
     redirect: "error",
   });
   ```

3. **Fetch.ai ASI:One agents (Python 3, server-side HMAC):**
   ```python
   import hmac, json, os, urllib.request
   key, pid = os.environ["MS_INGEST_KEY"], os.environ["MS_PROJECT_ID"]
   h = "u_" + hmac.digest(key.encode(), f"{pid}:fetch:{sender}".encode(), "sha256").hex()[:24]
   req = urllib.request.Request("https://app.merryshipmas.com/api/v1/public/users", method="POST",
     data=json.dumps({"project_id": pid, "channel": "fetch", "hashed_person_id": h}).encode(),
     headers={"Content-Type": "application/json"})
   req.add_unredirected_header("X-MS-Ingest-Key", key)
   urllib.request.urlopen(req, timeout=3)
   ```

Keep raw phone numbers and wallet/agent addresses on your server. Never send raw sender IDs in the telemetry body, and never expose `MS_INGEST_KEY` in browser code.

## Open Public Leaderboard API

Build dashboards, bots, or alerts on top of live Merry Shipmas traction (`GET https://app.merryshipmas.com/api/v1/public/leaderboard`, CORS `*`, 15s cache, zero PII). See [`ai-system/README.md`](./ai-system/README.md) for the exact JSON shape.
