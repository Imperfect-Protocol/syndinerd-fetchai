# Agent Pairing v2 — `@syndinerd join 0x…`

*Design note — no code yet. Extends the identity model in ENDPOINT.md /
player-seed-code-identity.md. Part of the Town Planner scope (see
[TOWN_PLANNER.md](./TOWN_PLANNER.md)).*

## The flow we are moving to

Today the pairing code travels by hand: the player copies `0x…` out of the
app and (someday) pastes it into agent chat. We move away from any fixed,
hard-coded town binding (`SYNDINERD_CODE` env) to **per-sender binding,
self-service from the app**:

1. The player opens **a new game** — auto-generated, e.g.
   `https://syndinerd.imperfectprotocol.ie/merry_shipmas`.
2. The URL slug names the player: `merry_shipmas` → **Merry Shipmas**
   (split on `_`, capitalise each word). No typing, no forms.
3. The Artificial God's console greets the new town with a message:
   *"Tell the @syndinerd agent on ASI:One: `@syndinerd join 0x9818…`"*
   (the town's pairing code rendered right there).
4. The player says exactly that to the agent on asi1.ai. The agent
   **keeps** the code, binds it to the ASI:One sender address, and
   confirms in character.

From then on that sender's chat routes to their town. No env var, no
deployment change per player — the agent is fully multi-tenant.

## Agent-local commands (never routed to the app)

The agent gains a small set of **own commands** it handles itself and never
sends to the God:

| Command | Effect |
|---|---|
| `join 0x…` | bind this sender to the town; validate once via `GET /agent/identity?code=…`, then store sender→code in memory (per-sender map, already exists) |
| `leave` | drop this sender's binding |
| `whoami` | read back the bound town's name/day from the identity endpoint (read-only, no secrets) |

Everything else stays game chat and routes to the God. Unknown codes fail
closed: the agent tries `/agent/identity`, and on `ok:false` refuses the
binding with an in-character message. Codes are secrets — the agent never
echoes them back in full after the join message.

## What changes where

- **UI** — new-game entry point: auto-generated slug URL, slug→name
  derivation (`merry_shipmas` → "Merry Shipmas"), and the console greeting
  template that renders the pairing instruction with the town's code.
- **Convex backend / HTTP** — no new endpoints required for the core flow
  (`/agent/identity` already validates a code). Optional hardening: a
  `boundSender` registry in Convex so bindings survive agent restarts and
  can be revoked from the app (`GET /agent/identity` gains a sender check).
- **Fetch.ai agent** — the local command table above; removal of the
  `SYNDINERD_CODE` default binding (env var becomes fallback only);
  per-sender binding map gains persistence via Agent Storage (hosted
  agents reset globals between invocations).
- **Pairing method** — the code remains the capability secret; what
  changes is only who carries it: the player's own chat instead of our
  deployment config.

---

Copyright (c) 2026 NERDCONF and Sadhbh Code and Imperfect Protocol
