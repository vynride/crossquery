from __future__ import annotations

import pytest

from app.config import Settings
from app.planner.llm import LLMClient, LLMInvalidJSON, parse_json_object


class FakeBedrock:
    def __init__(self, blocks, stop="end_turn"):
        self.blocks = blocks
        self.stop = stop
        self.calls: list[dict] = []

    def converse(self, **kwargs):
        self.calls.append(kwargs)
        return {"output": {"message": {"content": self.blocks}}, "stopReason": self.stop}


def _client(blocks, **overrides) -> tuple[LLMClient, FakeBedrock]:
    settings = Settings(
        _env_file=None, llm_provider="bedrock", llm_model="openai.gpt-oss-120b-1:0", **overrides
    )
    client = LLMClient(settings)
    fake = FakeBedrock(blocks)
    client._bedrock = fake
    return client, fake


def test_bedrock_structured_skips_reasoning_and_sets_max_tokens():
    client, fake = _client(
        [
            {"reasoningContent": {"reasoningText": {"text": "thinking..."}}},
            {"text": '```json\n{"version": "plan.v1"}\n```'},
        ],
        llm_max_tokens=1234,
    )
    assert client.configured
    assert client.structured("sys", "user", {"type": "object"}) == {"version": "plan.v1"}
    call = fake.calls[0]
    assert call["modelId"] == "openai.gpt-oss-120b-1:0"
    assert call["inferenceConfig"] == {"maxTokens": 1234}
    assert "JSON schema" in call["system"][0]["text"]


def test_bedrock_text_strips_inline_reasoning():
    client, _ = _client([{"text": "<reasoning>hmm</reasoning>Two claims matched."}])
    assert client.text("sys", "user") == "Two claims matched."


def test_parse_json_object_tolerates_prose_and_rejects_garbage():
    assert parse_json_object('Here you go: {"a": 1} done') == {"a": 1}
    with pytest.raises(LLMInvalidJSON):
        parse_json_object("no json here")
    with pytest.raises(LLMInvalidJSON):
        parse_json_object("[1, 2]")
