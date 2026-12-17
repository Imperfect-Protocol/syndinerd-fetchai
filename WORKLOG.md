# WORK

## 2026-12-14 — fetch-agent: implement FETCHAI.md (SyndiNERD God proxy)

- Read spec: `/Users/sadhbh/.opencode/plan/FETCHAI.md` and `/Users/sadhbh/.opencode/plan/ENDPOINT.md`.
- Implemented `fetch-agent/god_client.py`: small HTTP proxy for SyndiNERD God (`POST /agent`, `GET /agent/state`, `GET /agent/identity`) using `Authorization: Bearer` header; no economy logic; no key/code logging.
- Rewired `fetch-agent/agent.py`: removed `city_commander` authority path; added per-sender town-code memory (`code 0x...` bind / remembered / `SYNDINERD_CODE` default); proxies commands to God and returns deterministic reply verbatim; keeps Chat Protocol ack, 15s SLA fallback, telemetry ping on real text only, bounded history.
- Updated `fetch-agent/.env.example` and `fetch-agent/README.md` for `SYNDINERD_AGENT_URL` / `SYNDINERD_API_KEY` / `SYNDINERD_CODE`.
- Replaced `fetch-agent/test_smoke.py` with mocked God HTTP smoke tests (proxy, code binding, missing code, 401/unknown code, SLA fallback, telemetry fail-safe).
- Marked `fetch-agent/city_commander.py` as retired (no longer imported).

Verification:
- `python3 -m py_compile fetch-agent/agent.py fetch-agent/fetch_users_ping.py fetch-agent/god_client.py fetch-agent/llm_client.py fetch-agent/register_stub.py fetch-agent/test_smoke.py` ✅
- `python3 fetch-agent/test_smoke.py` ✅ (11 tests, OK)

Notes:
- Default behavior returns God reply verbatim (no LLM re-voicing) to preserve deterministic numbers/names/days.
- Did not change Convex/ENDPOINT server side (parallel task).

## 2026-12-17 — ASI:One session: avctl hosting, build pipeline, agent design docs

- Installed `avctl` (brew, fetchai/avctl/avctl), logged in, listed the hosted agent **SyndiNERD** (`agent1qwuqrps8u49t6asess27zhwjq8qeashlu3zz7zye9jq6yj936qxsz03pgqn`); fetched its logs.
- Found and root-caused the hosted chat crash: `StorageLogger.info() takes 2 positional arguments but 3 were given` — printf-style logger args are unsupported on the hosted runner; every inbound envelope died. **Fix applied in `fetch-agent/agent.py` (f-strings), NOT yet deployed.**
- Hosted-mode adaptations in `fetch-agent/agent.py`: optional `AGENT_SEED` (hosted manages identity), Python 3.14 event-loop guard, module-level `agent = create_uagent()` for the hosted runner.
- New `fetch-agent/pyproject.toml` (uagents>=0.25.5 only — all helpers are stdlib).
- New top-level `build-agent.sh`: assembles clean `dist/` (4 runtime .py + pyproject + `docs/README.md` + `.avctl/config.toml`), builds `dist/.env` from `.env.example` with OS-environment overrides (secrets stay in the shell; `~/.syndinerd/set-vars.sh` sourced if present); avctl config copied from `~/.syndinerd/config.toml` when present (keeps deploys targeting the same agent).
- New top-level `Makefile`: `clean`, `build`, `deploy`, `run_tests`, `run`, `watch_logs`.
- Verified: build clean, module import smoke test OK, 11 smoke tests OK, `agent.sh curl` passes (401 fail-closed without key, live God reply with key — Day 106 town state).
- New `fetch-agent/docs/README.md` (product README for the hosted agent, copied into `dist/`).
- Design docs (no code yet): `fetch-agent/docs/LLM_REVOICING.md` (letter → normalised TownRequest), `fetch-agent/docs/TOWN_PLANNER.md` (deterministic credit-gated build scheduler; RCPSP, not MILP), `fetch-agent/docs/AGENT_PAIRING.md` (self-service `@syndinerd join 0x…` pairing, agent-local commands).
- Cross-repo: planning task `town-planner-and-pairing` appended to `imperfect-labs/syndinerd/WORK.md` (+ `docs/town-planner-and-pairing.md` there) for Big Pickle.
- User rules recorded: never create/write `.env` (user-owned); never write into `~/.*`; answer questions without acting.
- Handover doc moved by user to `~/.opencode/plan/HANDOVER-syndinerd.md`.

Pending:
- `make deploy` (StorageLogger fix + hosted-mode code) — awaits go.
- After deploy: `make watch_logs` + live test `@syndinerd status`.
- MS pipeline: ship v1 on web, feedback 2/2/1, `nebius_public_repo` URL, submit before Sun 20 Dec 08:59 Europe/Warsaw.
