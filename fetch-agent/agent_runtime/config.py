"""Agent-level configuration constants and seed validation."""

LOOP_MARGIN_SECONDS = 3.0
SELF_CHECK_TIMEOUT_SECONDS = 15.0

_PLACEHOLDER_SEEDS = {
    "",
    "replace-with-a-unique-random-seed-phrase",
    "replace-with-a-random-seed-phrase",
    "shipmas-dev-seed-change-me",
}


def is_placeholder_seed(seed: str) -> bool:
    cleaned = (seed or "").strip()
    return cleaned in _PLACEHOLDER_SEEDS or cleaned.startswith("replace-with-")
