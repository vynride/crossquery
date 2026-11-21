from __future__ import annotations

import json
import os
import re
import time
from typing import Any
from urllib.parse import quote

import httpx
from openai import OpenAI

from app.config import Settings


class LLMNotConfigured(RuntimeError):
    pass


class LLMError(RuntimeError):
    pass


class LLMInvalidJSON(LLMError):
    pass


_REASONING_RE = re.compile(r"<(reasoning|think)>.*?</\1>", re.DOTALL | re.IGNORECASE)
_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def _clean_text(content: str) -> str:
    """Drop inline reasoning blocks some open-weight models (e.g. gpt-oss) emit."""
    return _REASONING_RE.sub("", content).strip()


def parse_json_object(content: str) -> dict[str, Any]:
    """Parse a JSON object from model output, tolerating reasoning tags, fences and prose."""
    text = _FENCE_RE.sub("", _clean_text(content)).strip()
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise LLMInvalidJSON(f"LLM returned invalid JSON: {content[:500]}") from None
        try:
            value = json.loads(text[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMInvalidJSON(f"LLM returned invalid JSON: {content[:500]}") from exc
    if not isinstance(value, dict):
        raise LLMInvalidJSON(f"LLM returned JSON that is not an object: {content[:500]}")
    return value


def _schema_instruction(schema: dict[str, Any]) -> str:
    return (
        "Respond with a single JSON object matching this JSON schema. Output only the JSON, "
        f"with no prose or code fences. Schema: {json.dumps(schema)}"
    )


class _BedrockBearerClient:
    """Minimal Converse client authenticated with a Bedrock API key (bearer token)."""

    _RETRY_STATUS = frozenset({429, 500, 502, 503, 504})

    def __init__(self, region: str, token: str, attempts: int = 5) -> None:
        self.base_url = f"https://bedrock-runtime.{region}.amazonaws.com"
        self.token = token
        self.attempts = attempts

    def converse(self, *, modelId: str, **body: Any) -> dict[str, Any]:
        url = f"{self.base_url}/model/{quote(modelId, safe='')}/converse"
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}
        response: httpx.Response | None = None
        for attempt in range(self.attempts):
            response = httpx.post(url, headers=headers, json=body, timeout=300)
            if response.status_code not in self._RETRY_STATUS:
                break
            time.sleep(min(2**attempt, 20))
        assert response is not None
        if response.status_code >= 400:
            raise LLMError(f"HTTP {response.status_code}: {response.text[:500]}")
        return response.json()


class LLMClient:
    """Thin wrapper over an OpenAI-compatible endpoint or Amazon Bedrock."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client: OpenAI | None = None
        self._bedrock: Any = None

    @property
    def provider(self) -> str:
        return self.settings.llm_provider.strip().lower()

    @property
    def configured(self) -> bool:
        if self.provider == "bedrock":
            return bool(self.settings.llm_model)
        return bool(self.settings.openai_api_key)

    # ---- OpenAI-compatible -------------------------------------------------

    @property
    def client(self) -> OpenAI:
        if not self.settings.openai_api_key:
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

    # ---- Bedrock -----------------------------------------------------------

    @property
    def bedrock(self) -> Any:
        if not self.settings.llm_model:
            raise LLMNotConfigured("LLM_MODEL is not set")
        if self._bedrock is None:
            s = self.settings
            token = s.aws_bearer_token_bedrock or os.environ.get("AWS_BEARER_TOKEN_BEDROCK", "")
            if token and not s.aws_access_key_id:
                # boto3 resolves SigV4 credentials eagerly even for bearer auth, which breaks
                # when the local AWS profile is unusable, so call the REST API directly.
                self._bedrock = _BedrockBearerClient(s.aws_region, token)
            else:
                import boto3
                from botocore.config import Config

                session = boto3.Session(
                    aws_access_key_id=s.aws_access_key_id or None,
                    aws_secret_access_key=s.aws_secret_access_key or None,
                    aws_session_token=s.aws_session_token or None,
                    region_name=s.aws_region,
                )
                self._bedrock = session.client(
                    "bedrock-runtime",
                    config=Config(
                        retries={"max_attempts": 5, "mode": "adaptive"},
                        read_timeout=300,
                    ),
                )
        return self._bedrock

    def _converse(self, system: str, user: str, temperature: float | None) -> str:
        inference: dict[str, Any] = {"maxTokens": self.settings.llm_max_tokens}
        if temperature is not None:
            inference["temperature"] = temperature
        try:
            response = self.bedrock.converse(
                modelId=self.settings.llm_model,
                system=[{"text": system}],
                messages=[{"role": "user", "content": [{"text": user}]}],
                inferenceConfig=inference,
            )
        except LLMNotConfigured:
            raise
        except Exception as exc:
            raise LLMError(f"Bedrock request failed: {exc}") from exc
        blocks = response.get("output", {}).get("message", {}).get("content", [])
        # Skip reasoningContent blocks; keep only the final answer text.
        text = "".join(b["text"] for b in blocks if "text" in b)
        if not text and response.get("stopReason") == "max_tokens":
            raise LLMError("Bedrock response hit LLM_MAX_TOKENS before producing an answer")
        return _clean_text(text)

    # ---- Public API --------------------------------------------------------

    def structured(
        self,
        system: str,
        user: str,
        schema: dict[str, Any],
        name: str = "plan",
        temperature: float | None = None,
    ) -> dict[str, Any]:
        if self.provider == "bedrock":
            content = self._converse(
                f"{system}\n\n{_schema_instruction(schema)}", user, temperature
            )
            return parse_json_object(content or "{}")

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
        except LLMNotConfigured:
            raise
        except Exception:  # noqa: BLE001
            response = self.client.chat.completions.create(
                model=self.settings.llm_model,
                messages=messages + [{"role": "system", "content": _schema_instruction(schema)}],
                response_format={"type": "json_object"},
                **self._sampling(temperature),
            )
        return parse_json_object(response.choices[0].message.content or "{}")

    def text(self, system: str, user: str, temperature: float | None = None) -> str:
        if self.provider == "bedrock":
            return self._converse(system, user, temperature)
        response = self.client.chat.completions.create(
            model=self.settings.llm_model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            **self._sampling(temperature),
        )
        return _clean_text(response.choices[0].message.content or "")
