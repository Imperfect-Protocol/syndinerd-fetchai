"""
Small HTTP client for the SyndiNERD God (Convex /agent endpoints).

This module is a proxy only: no economy logic, no state, no numbers.
Auth is sent via header and never logged.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

DEFAULT_TIMEOUT_SECONDS = 10.0


class GodClient:
    def __init__(self) -> None:
        self.base = (os.environ.get("SYNDINERD_AGENT_URL") or "").rstrip("/")
        self.key = (os.environ.get("SYNDINERD_API_KEY") or "").strip()
        self.default_code = (os.environ.get("SYNDINERD_CODE") or "").strip().lower()

    @property
    def configured(self) -> bool:
        return bool(self.base and self.key)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _request(self, req: urllib.request.Request, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> dict[str, Any]:
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                body = ""
            try:
                data = json.loads(body) if body else {}
            except Exception:
                data = {}
            if isinstance(data, dict) and data.get("error"):
                return {"error": str(data["error"]), "status": exc.code}
            return {"error": f"http_{exc.code}", "status": exc.code}

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(
            f"{self.base}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers=self._headers(),
            method="POST",
        )
        return self._request(req)

    def _get(self, path: str) -> dict[str, Any]:
        req = urllib.request.Request(
            f"{self.base}{path}",
            headers=self._headers(),
            method="GET",
        )
        return self._request(req)

    def command(self, code: str, text: str) -> dict[str, Any]:
        return self._post("/agent", {"code": code, "command": text})

    def state(self, code: str) -> dict[str, Any]:
        return self._get(f"/agent/state?code={code}")

    def identity(self, code: str) -> dict[str, Any]:
        return self._get(f"/agent/identity?code={code}")
