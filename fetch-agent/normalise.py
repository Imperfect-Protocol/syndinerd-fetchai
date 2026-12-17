"""
Normalise free-form player letters into a TownRequest via LLM.

The LLM is the normaliser/parser. Python only validates/coerces the returned
JSON shape for safety; it does not map synonyms or parse letters heuristically.
The deterministic planner owns order/cost/timing.
"""


import json
import logging
import re
import urllib.error
import urllib.request
from typing import Any

from llm_client import _float_env, resolve_llm_config

LOGGER = logging.getLogger("shipmas.fetch_agent.normalise")

CLOSED_KINDS = (
    "town_hall",
    "house",
    "dock",
    "fishboat",
    "market",
    "church",
    "yard",
    "car_park",
)

_WORD_NUM = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}

SYSTEM_PROMPT = """Normalise the user's message into JSON. Output only JSON.

Allowed tokens:
- op: plan_town | chat
- kind: town_hall | house | dock | fishboat | market | church | yard | car_park | unknown

Schema:
{"op":"plan_town","items":[{"kind":"<kind>","count":<integer>,"placement":[{"area":"<text>","count":<integer>}]}],"meta":{"tone":"letter|command","raw_length":<integer>}}
{"op":"chat"}

Use only allowed tokens. Preserve requested counts and placement area words. No order, costs, totals, or timing.

Examples of synonyms (examples only; any other synonym should be treated the same way):
"homes" -> house
"market place" -> market
"fishing boats" -> fishboat
"""


REPAIR_PROMPT = """Your previous output was not valid TownRequest JSON.
Error: {error}
Return ONLY the corrected JSON object."""


def _norm_space(value: str) -> str:
    return " ".join((value or "").strip().split())


def _coerce_count(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 1 else None
    if isinstance(value, float) and value.is_integer():
        iv = int(value)
        return iv if iv >= 1 else None
    if isinstance(value, str):
        s = value.strip().lower()
        if s.isdigit():
            iv = int(s)
            return iv if iv >= 1 else None
        if s in _WORD_NUM:
            return _WORD_NUM[s]
    return None


def _clean_placement(raw: Any) -> list[dict[str, Any]] | None:
    if not isinstance(raw, list):
        return None
    out: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        area = _norm_space(str(entry.get("area") or ""))
        if not area:
            continue
        count = _coerce_count(entry.get("count"))
        item: dict[str, Any] = {"area": area}
        if count is not None:
            item["count"] = count
        out.append(item)
    return out or None


def _normalise_item(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    count = _coerce_count(raw.get("count")) or 1
    kind_raw = _norm_space(str(raw.get("kind") or ""))
    kind = kind_raw.lower().replace("-", "_").replace(" ", "_")
    if kind in CLOSED_KINDS:
        item: dict[str, Any] = {"kind": kind, "count": count}
        placement = _clean_placement(raw.get("placement"))
        if placement:
            item["placement"] = placement
        return item

    verbatim = _norm_space(str(raw.get("verbatim") or raw.get("name") or kind_raw or ""))
    if not verbatim:
        return None
    item = {"kind": "unknown", "count": count, "verbatim": verbatim}
    placement = _clean_placement(raw.get("placement"))
    if placement:
        item["placement"] = placement
    return item


def validate_town_request(obj: Any, *, raw_length: int = 0) -> dict[str, Any]:
    if not isinstance(obj, dict):
        raise ValueError("TownRequest must be a JSON object")
    op = str(obj.get("op") or "").strip().lower()
    if op == "chat":
        return {"op": "chat"}
    if op != "plan_town":
        if not isinstance(obj.get("items"), list):
            return {"op": "chat"}
        op = "plan_town"

    raw_items = obj.get("items")
    if not isinstance(raw_items, list):
        raise ValueError("TownRequest.items must be a list")

    items: list[dict[str, Any]] = []
    for raw in raw_items:
        item = _normalise_item(raw)
        if item is not None:
            items.append(item)

    if not items:
        return {"op": "chat"}

    out: dict[str, Any] = {"op": "plan_town", "items": items}
    meta = obj.get("meta") if isinstance(obj.get("meta"), dict) else {}
    out["meta"] = {
        "tone": str(meta.get("tone") or "command"),
        "raw_length": _coerce_count(meta.get("raw_length")) or raw_length,
    }
    return out


def _extract_json_object(text: str) -> dict[str, Any]:
    clean = (text or "").strip()
    if not clean:
        raise ValueError("empty LLM response")
    try:
        obj = json.loads(clean)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    match = re.search(r"\{.*\}", clean, re.DOTALL)
    if match:
        obj = json.loads(match.group(0))
        if isinstance(obj, dict):
            return obj
    raise ValueError("no JSON object found")


def _llm_json_call(user_text: str, *, timeout_seconds: float, repair_error: str | None = None) -> str:
    cfg = resolve_llm_config()
    if not cfg["api_key"] or not cfg["model_id"]:
        raise RuntimeError("llm_not_configured")

    system = SYSTEM_PROMPT
    if repair_error:
        system = SYSTEM_PROMPT + "\n\n" + REPAIR_PROMPT.format(error=repair_error[:300])

    body: dict[str, Any] = {
        "model": cfg["model_id"],
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user_text},
        ],
        "temperature": 0,
        "max_tokens": 500,
        "response_format": {"type": "json_object"},
    }

    req = urllib.request.Request(
        f'{cfg["base_url"]}/chat/completions',
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f'Bearer {cfg["api_key"]}',
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if repair_error is None and exc.code in (400, 422):
            body.pop("response_format", None)
            req2 = urllib.request.Request(
                f'{cfg["base_url"]}/chat/completions',
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f'Bearer {cfg["api_key"]}'},
                method="POST",
            )
            with urllib.request.urlopen(req2, timeout=timeout_seconds) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        else:
            raise
    choices = data.get("choices") or []
    content = ""
    if choices:
        content = ((choices[0].get("message") or {}).get("content") or "").strip()
    return content


def normalise_letter(user_text: str, *, timeout_seconds: float | None = None) -> dict[str, Any]:
    """Return a TownRequest dict ({op:plan_town|chat,...}) or a structured error dict.

    Normalisation is performed by the LLM. Python only validates the JSON shape.
    """
    raw = (user_text or "").strip()
    if not raw:
        return {"op": "chat"}

    cfg = resolve_llm_config()
    if not (cfg["api_key"] and cfg["model_id"]):
        return {
            "op": "error",
            "error": "llm_not_configured",
            "message": "LLM normalisation is not configured. Set NEBIUS_API_KEY + NEBIUS_MODEL_ID (or OPENAI_API_KEY) so I can understand your letter.",
        }

    timeout = timeout_seconds if timeout_seconds is not None else min(_float_env("LLM_TIMEOUT_SECONDS", 12.0), 10.0)
    last_error = "unknown parse error"
    for attempt in range(2):  # initial + one repair retry
        try:
            repair_error = None if attempt == 0 else last_error
            system = SYSTEM_PROMPT
            if repair_error:
                system = SYSTEM_PROMPT + "\n\n" + REPAIR_PROMPT.format(error=repair_error[:300])
            LOGGER.debug("Town normalise LLM prompt (attempt %s): system=%s user=%s", attempt + 1, system, raw)
            content = _llm_json_call(raw, timeout_seconds=timeout, repair_error=repair_error)
            LOGGER.debug("Town normalise LLM output (attempt %s): %s", attempt + 1, content)
            obj = _extract_json_object(content)
            return validate_town_request(obj, raw_length=len(raw))
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            LOGGER.debug("Town normalise attempt %s failed: %s", attempt + 1, last_error)

    return {
        "op": "error",
        "error": "normalise_failed",
        "message": "I couldn't understand that as a town plan. Please rephrase it as a simple list of buildings (for example: 10 houses, 1 market, 2 yards, 3 boats, 1 church).",
    }
