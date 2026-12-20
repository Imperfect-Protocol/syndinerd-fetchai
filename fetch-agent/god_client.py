"""Small HTTP client for the SyndiNERD God (Convex /agent endpoints).

This module is a proxy only: no economy logic, no state, no numbers.
Auth is sent via header and never logged.
"""

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

DEFAULT_TIMEOUT_SECONDS = 10.0


class GodClient:
    def __init__(self) -> None:
        self.base = (os.environ.get("SYNDINERD_AGENT_URL") or "").rstrip("/")
        self.key = (os.environ.get("SYNDINERD_API_KEY") or "").strip()

    @property
    def configured(self) -> bool:
        return bool(self.base and self.key)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _request(
        self,
        req: urllib.request.Request,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> dict[str, Any]:
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            return self._http_error(exc)

    def _http_error(self, exc: urllib.error.HTTPError) -> dict[str, Any]:
        body = self._read_error_body(exc)
        try:
            data = json.loads(body) if body else {}
        except Exception:
            data = {}
        if isinstance(data, dict) and data.get("error"):
            return {"error": str(data["error"]), "status": exc.code}
        return {"error": f"http_{exc.code}", "status": exc.code}

    def _read_error_body(self, exc: urllib.error.HTTPError) -> str:
        try:
            return exc.read().decode("utf-8", errors="replace")
        except Exception:
            return ""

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

    def maps(self, code: str) -> dict[str, Any]:
        return self._get(f"/agent/maps?code={code}")

    def ping(self, code: str | None = None, timeout: float = 15.0) -> dict[str, Any]:
        """Lightweight GET against the app's agent door (self check app)."""
        started = time.perf_counter()
        path = "/agent/identity" + (f"?code={code}" if code else "")
        req = urllib.request.Request(
            f"{self.base}{path}", headers=self._headers(), method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = int(getattr(resp, "status", 200) or 200)
                return self._ping_result(started, status < 500, status)
        except urllib.error.HTTPError as exc:
            return self._ping_result(started, exc.code < 500, exc.code)
        except Exception as exc:
            return {
                "ok": False,
                "status": None,
                "latency_ms": self._elapsed_ms(started),
                "error": f"{type(exc).__name__}: {exc}",
            }

    def _ping_result(self, started: float, ok: bool, status: int) -> dict[str, Any]:
        return {"ok": ok, "status": status, "latency_ms": self._elapsed_ms(started)}

    def _elapsed_ms(self, started: float) -> int:
        return max(1, int((time.perf_counter() - started) * 1000))
