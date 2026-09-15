from __future__ import annotations

import json
from typing import Any

from openai import OpenAI

from app.config import Settings


class LLMNotConfigured(RuntimeError):
    pass


class LLMError(RuntimeError):
    pass


class LLMClient:
    """Thin wrapper over an OpenAI-compatible endpoint."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client: OpenAI | None = None

    @property
    def configured(self) -> bool:
        return bool(self.settings.openai_api_key)

    @property
    def client(self) -> OpenAI:
        if not self.configured:
            raise LLMNotConfigured("OPENAI_API_KEY is not set")
        if self._client is None:
            self._client = OpenAI(
                api_key=self.settings.openai_api_key,
                base_url=self.settings.openai_base_url,
            )
        return self._client

    def _sampling(self, temperature: float | None) -> dict[str, Any]:
        # Some reasoning models only accept the default temperature; only send it
        # when explicitly requested.
        return {} if temperature is None else {"temperature": temperature}

    def structured(
        self,
        system: str,
        user: str,
        schema: dict[str, Any],
        name: str = "plan",
        temperature: float | None = None,
    ) -> dict[str, Any]:
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        try:
            response = self.client.chat.completions.create(
                model=self.settings.llm_model,
                messages=messages,
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": name, "schema": schema, "strict": False},
                },
                **self._sampling(temperature),
            )
        except Exception:  # noqa: BLE001
            response = self.client.chat.completions.create(
                model=self.settings.llm_model,
                messages=messages
                + [
                    {
                        "role": "system",
                        "content": "Respond with a single JSON object matching the schema. "
                        f"Schema: {json.dumps(schema)}",
                    }
                ],
                response_format={"type": "json_object"},
                **self._sampling(temperature),
            )
        content = response.choices[0].message.content or "{}"
        try:
            return json.loads(content)
        except json.JSONDecodeError as exc:
            raise LLMError(f"LLM returned invalid JSON: {content[:500]}") from exc

    def text(self, system: str, user: str, temperature: float | None = None) -> str:
        response = self.client.chat.completions.create(
            model=self.settings.llm_model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            **self._sampling(temperature),
        )
        return response.choices[0].message.content or ""
