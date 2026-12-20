# nebius-telemetry-badge

*Spec: `/Users/sadhbh/.opencode/plan/NEBIUS_TELEMETRY_TASK.md` (authoritative);
tracked in `SYNDINERD_MASTER.md` §nebius-telemetry-badge and `WORK.md`.*

## Goal

Surface REAL Nebius runtime telemetry (live model id, latency, tokens/s)
as one badge line in every LLM-backed chat reply of the @syndinerd agent
for the Merry Shipmas `nebius-open` Power-Up. Values come only from the
live API response/config at runtime — never hardcoded, estimated or
fabricated; silence is always allowed when telemetry is missing.

Badge shape (one line):

```
Nebius Token Factory | <model id> | <latency> ms | <tokens> tok/s
```

- `tok/s` omitted when completion tokens are unavailable;
- whole line omitted when telemetry is missing;
- LLM-backed replies only (letter normalisation → `plan_town` flow);
  direct God-proxy replies (e.g. `status`) get no badge.

## Constraints

- No `.env` changes.
- No `from __future__ import annotations` in runtime modules (Agentverse
  disallows it) — sweep the shipped modules and fix any annotation syntax
  that depended on it.
- `ctx.logger` calls take a single string only (no printf-style args).
- 15s SLA budget untouched (string formatting only, no extra API calls).
- Token-budget ledger deduction semantics unchanged.

## Implementation

- **NT-1 — `llm_client.py`:** `telemetry_from_response(data, model_fallback,
  latency_ms)` builds `{model, latency_ms, prompt_tokens,
  completion_tokens, tokens_per_sec?}` from the real response (`model`
  from the response, falling back to the configured model id; usage
  tokens from `usage`; `tokens_per_sec = completion_tokens /
  (latency_ms / 1000)` only when `completion_tokens > 0`). `complete_sync`
  measures latency around the actual HTTP call only and returns
  `telemetry` alongside its existing fields (stub path has no telemetry).
- **NT-2 — `normalise.py`:** `_llm_text_call` measures latency around the
  HTTP call, builds telemetry via the shared helper, returns
  `(content, used_tokens, telemetry)`; `normalise_letter()` adds
  `result["telemetry"]` on `plan_town` results. Token-budget deduction
  stays exactly `used_tokens` from `usage.total_tokens`.
- **NT-3 — `agent.py`:** `_telemetry_badge(telemetry)` formats the single
  badge line (or `""` when missing); `run_god_task` appends it to the
  `plan_town` reply text (done/budget/stalled/error). Direct God-proxy
  replies and `continue` resumes (no LLM call) get no badge.
- **NT-4 — hosting-compat sweep:** verify no shipped runtime module has
  `from __future__ import annotations`; verify every `ctx.logger` call is
  single-string.
- **NT-5 — tests:** mocked LLM telemetry → badge line with the mocked
  model/latency/tok/s; different mocked telemetry → different badge
  (proves not hardcoded); no telemetry / direct proxy → no badge;
  telemetry helper unit tests (tokens_per_sec only when completion tokens
  > 0, model fallback).
- **NT-6 — bookkeeping:** this doc + `WORK.md` chapter (this file).
- **NT-7 — optional app console surfacing:** skipped unless trivial (not
  needed for the agent judge requirement; no new UI invented).

## Verification (2026-12-18)

- py_compile all modules OK.
- `test_normalise` 46 OK, `test_llm_client` 5 OK, `test_simulator` 35 OK,
  `test_planner` 24 OK, `test_placement` 57 OK, `test_town_loop` 24 OK,
  `test_smoke` 32 OK; `dist/` rebuilt (shipped modules clean).
- Grep: no `from __future__ import annotations` in the shipped runtime
  modules (agent, god_client, llm_client, fetch_users_ping, normalise,
  pairing, planner, simulator, town_loop, placement) nor in `dist/`; all
  `ctx.logger` calls single-string; no `.env` changes.
- NT-7 (app console surfacing) skipped — not trivial, no new UI invented
  per spec.

---

Copyright (c) 2026 NERDCONF and Sadhbh Code and Imperfect Protocol
