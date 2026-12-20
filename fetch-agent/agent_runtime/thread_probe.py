"""Run a blocking probe in a daemon thread with a hard timeout."""

import threading
import time
from typing import Any, Callable


class ThreadProbe:
    def run(
        self,
        probe: Callable[[], Any],
        timeout: float,
    ) -> tuple[Any, float, str | None]:
        """Return (value, elapsed_seconds, error); the daemon never blocks."""
        box: dict[str, Any] = {}

        def runner() -> None:
            try:
                box["value"] = probe()
            except Exception as exc:
                box["error"] = f"{type(exc).__name__}: {exc}"

        worker = threading.Thread(target=runner, daemon=True)
        started = time.monotonic()
        worker.start()
        worker.join(timeout)
        elapsed = time.monotonic() - started
        if worker.is_alive():
            return None, elapsed, "timeout"
        if "error" in box:
            return None, elapsed, box["error"]
        return box.get("value"), elapsed, None
