from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ReviewerConfig:
    name: str
    base_url: str
    model: str
    api_key: str = ""
    api_key_env: str = ""
    temperature: float = 0.0
    max_tokens: int = 400
    seed: int | None = None

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> "ReviewerConfig":
        return cls(
            name=str(value["name"]), base_url=str(value["base_url"]), model=str(value["model"]),
            api_key=str(value.get("api_key") or ""), api_key_env=str(value.get("api_key_env") or ""),
            temperature=float(value.get("temperature", 0)), max_tokens=int(value.get("max_tokens", 400)),
            seed=(int(value["seed"]) if value.get("seed") is not None else None),
        )

    def resolved_key(self) -> str:
        return self.api_key or (os.environ.get(self.api_key_env, "") if self.api_key_env else "")


class OpenAICompatibleClient:
    """Minimal OpenAI-compatible chat-completions client using stdlib only."""

    def __init__(self, config: ReviewerConfig, timeout_seconds: float = 60):
        self.config = config
        self.timeout_seconds = timeout_seconds

    def chat(self, prompt: str) -> dict[str, Any]:
        if not self.config.base_url or not self.config.model:
            raise ValueError(f"reviewer {self.config.name} has empty base_url/model")
        body = {
            "model": self.config.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
        }
        if self.config.seed is not None:
            body["seed"] = int(self.config.seed)
        headers = {"Content-Type": "application/json"}
        key = self.config.resolved_key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        request = urllib.request.Request(
            self.config.base_url.rstrip("/") + "/chat/completions",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:1000]
            raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
        choice = payload.get("choices", [{}])[0]
        message = choice.get("message", {})
        content = message.get("content") or message.get("reasoning_content") or ""
        return {"content": content, "raw": payload}


def parse_json_object(text: str) -> dict[str, Any]:
    """Parse a JSON object from plain text or a Markdown code block."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError(f"no JSON object in reviewer response: {text[:300]!r}")
    value = json.loads(text[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("reviewer JSON is not an object")
    return value
