"""Resolve the configured LLM provider from environment variables."""

import os

DEFAULT_NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1"
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_SYSTEM_PROMPT = (
    "You are a fast, specialized Agentverse agent on ASI:One. "
    "Complete the user's request with concrete steps or structured output in under 120 words."
)

_PLACEHOLDERS = {
    "your-nebius-api-key",
    "your-active-nebius-model-id",
    "your-openai-api-key",
}


class LlmConfigResolver:
    def clean_env(self, name: str, default: str = "") -> str:
        val = os.getenv(name, "").strip()
        if not val or val in _PLACEHOLDERS:
            return default
        return val

    def resolve(self) -> dict[str, str]:
        nebius_key = self.clean_env("NEBIUS_API_KEY")
        openai_key = self.clean_env("OPENAI_API_KEY")
        if nebius_key:
            return self._nebius_config(nebius_key)
        if openai_key:
            return self._openai_config(openai_key)
        return {
            "provider": "local-stub",
            "api_key": "",
            "base_url": DEFAULT_NEBIUS_BASE_URL,
            "model_id": (
                self.clean_env("NEBIUS_MODEL_ID")
                or self.clean_env("NEBIUS_MODEL")
                or self.clean_env("OPENAI_MODEL")
            ),
        }

    def _nebius_config(self, api_key: str) -> dict[str, str]:
        base_url = self.clean_env("NEBIUS_BASE_URL", DEFAULT_NEBIUS_BASE_URL).rstrip("/")
        model_id = self.clean_env("NEBIUS_MODEL_ID") or self.clean_env("NEBIUS_MODEL")
        return {
            "provider": "nebius-token-factory",
            "api_key": api_key,
            "base_url": base_url,
            "model_id": model_id,
        }

    def _openai_config(self, api_key: str) -> dict[str, str]:
        base_url = self.clean_env("OPENAI_BASE_URL", DEFAULT_OPENAI_BASE_URL).rstrip("/")
        model_id = self.clean_env("OPENAI_MODEL", DEFAULT_OPENAI_MODEL)
        return {
            "provider": "openai",
            "api_key": api_key,
            "base_url": base_url,
            "model_id": model_id,
        }
