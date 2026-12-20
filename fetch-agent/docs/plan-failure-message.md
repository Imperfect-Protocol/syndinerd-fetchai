# Plan-failure message explains what went wrong

## Goal

The plan-loop failure reply must tell the player what went wrong. Today the
template is `"Sorry, unfortunately there was some issues. <explain>"` where
the explanation (`loop.message`) trails a vague boilerplate opener — and can
even be missing, leaving a bare "Sorry, unfortunately there was some issues."
The explanation is the point of the message: it should be the message.

## Current behaviour

- `agent.py` `_run_town_plan`:
  - stalled: `"Sorry, unfortunately there was some issues. I stopped before finishing: {loop.message}"`
  - error: `"Sorry, unfortunately there was some issues. {loop.message}"`
- `town_loop.py` `_build_with_coords` exhaustion:
  `"building {label}: the God refused {tries} map-chosen spot(s). Last: {last_reply}"`
  — when the God refuses with an empty reply the message ends in a dangling
  "Last:".

## Expected result

- stalled: `Sorry, I stopped before finishing: <explanation>`
- error: `Sorry, the plan could not finish: <explanation>`
- `<explanation>` is always present: when `loop.message` is empty the
  fallback names the situation ("the plan has no next step for the town's
  current state" / "no explanation came back from the God").
- Refusal exhaustion reads `"building {label}: the God refused all N
  map-chosen spots; Last refusal: <reply>"` (singular "spot" for N=1) or
  `"…; the God gave no refusal detail"` when the reply was empty.

## Files

- `fetch-agent/agent.py` — `_run_town_plan` stalled/error text.
- `fetch-agent/town_loop.py` — `_build_with_coords` exhaustion message.

## Verification

- `python3 -m py_compile agent.py town_loop.py`
- unittest suites (`test_town_loop`, `test_placement`, `test_planner`,
  `test_simulator`, `test_normalise`, `test_smoke`) stay green.

---

Copyright (c) 2026 NERDCONF and Sadhbh Code and Imperfect Protocol
