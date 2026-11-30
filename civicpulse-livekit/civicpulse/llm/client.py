from __future__ import annotations

import json
import re
from typing import Any, Protocol

from urllib.parse import urlsplit

from openai import AsyncAzureOpenAI, AsyncOpenAI, BadRequestError

from civicpulse.logging_config import get_logger

logger = get_logger("civicpulse.llm.client")

JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


class LLMClient(Protocol):
    async def complete_json(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        """Execute a chat completion and return a parsed JSON object."""
        ...


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if not cleaned:
        raise ValueError("Empty LLM response")
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    match = JSON_BLOCK_RE.search(cleaned)
    if match:
        parsed = json.loads(match.group(1))
        if isinstance(parsed, dict):
            return parsed

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        parsed = json.loads(cleaned[start : end + 1])
        if isinstance(parsed, dict):
            return parsed

    raise ValueError(f"Could not parse JSON object from LLM output: {cleaned[:200]}")


class _BaseOpenAIJSONClient:
    model: str
    _client: AsyncOpenAI

    async def complete_json(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        attempts: list[dict[str, Any]] = [
            {"temperature": temperature, "response_format": {"type": "json_object"}},
            {"response_format": {"type": "json_object"}},
            {"temperature": temperature},
            {},
        ]
        last_exc: Exception | None = None
        for idx, extra_kwargs in enumerate(attempts):
            try:
                response = await self._client.chat.completions.create(
                    model=self.model,
                    messages=messages,  # type: ignore[arg-type]
                    **extra_kwargs,
                )
                content = response.choices[0].message.content or ""
                return _extract_json(content)
            except BadRequestError as exc:
                last_exc = exc
                logger.debug(
                    "Completion rejected optional params; retrying with simpler params",
                    extra={"structured": {"attempt": idx + 1, "error": str(exc)}},
                )
                continue
        assert last_exc is not None
        raise last_exc


class OpenAICompatibleLLMClient(_BaseOpenAIJSONClient):
    """Async OpenAI-compatible chat completion client (OpenAI, Ollama, vLLM, Azure v1, etc.)."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        model: str = "gpt-4o-mini",
        timeout_seconds: float = 30.0,
    ) -> None:
        self.model = model
        self._client = AsyncOpenAI(
            api_key=api_key or "not-set",
            base_url=base_url,
            timeout=timeout_seconds,
        )


class AzureOpenAILLMClient(_BaseOpenAIJSONClient):
    """Async Azure OpenAI client supporting both Azure v1 (/openai/v1) and classic endpoints."""

    def __init__(
        self,
        *,
        azure_endpoint: str,
        api_key: str,
        api_version: str = "2024-10-21",
        deployment: str,
        timeout_seconds: float = 30.0,
    ) -> None:
        if not azure_endpoint:
            raise ValueError("AZURE_OPENAI_ENDPOINT must be set for AzureOpenAILLMClient.")
        if not deployment:
            raise ValueError("AZURE_OPENAI_DEPLOYMENT must be set for AzureOpenAILLMClient.")

        cleaned = azure_endpoint.strip().rstrip("/")
        self.api_version = api_version
        self.model = deployment

        if cleaned.lower().endswith("/openai/v1"):
            self.azure_endpoint = cleaned
            self.is_v1_endpoint = True
            self._client = AsyncOpenAI(
                base_url=f"{cleaned}/",
                api_key=api_key or "not-set",
                timeout=timeout_seconds,
            )
        else:
            parsed = urlsplit(cleaned)
            origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else cleaned
            self.azure_endpoint = origin
            self.is_v1_endpoint = False
            self._client = AsyncAzureOpenAI(
                azure_endpoint=origin,
                api_key=api_key or "not-set",
                api_version=api_version,
                timeout=timeout_seconds,
            )
