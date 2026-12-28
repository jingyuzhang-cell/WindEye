from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TargetConfig:
    base_url: str
    model: str
    api_key: str = ""
    api_key_env: str = ""
    temperature: float = 0.0
    max_tokens: int = 256
    enable_thinking: bool | None = None
    # Optional provider-side sampling seed.  The project-level evaluator
    # passes the shared root `seed` here when one is configured.
    seed: int | None = None

    def key(self) -> str:
        return self.api_key or (os.environ.get(self.api_key_env, "") if self.api_key_env else "")


class TargetClient:
    def __init__(self, config: TargetConfig, timeout_seconds: float = 120):
        self.config = config
        self.timeout_seconds = timeout_seconds

    def _request(self, prompt: str) -> dict[str, Any]:
        body = {
            "model": self.config.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
            "stream": False,
        }
        if self.config.seed is not None:
            body["seed"] = int(self.config.seed)
        if self.config.enable_thinking is not None:
            body["chat_template_kwargs"] = {"enable_thinking": self.config.enable_thinking}
        headers = {"Content-Type": "application/json"}
        if self.config.key():
            headers["Authorization"] = "Bearer " + self.config.key()
        req = urllib.request.Request(
            self.config.base_url.rstrip("/") + "/chat/completions",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
        choice = payload.get("choices", [{}])[0]
        message = choice.get("message", {})
        return {
            "text": message.get("content") or message.get("reasoning_content") or "",
            "raw": payload,
            "finish_reason": choice.get("finish_reason"),
            "usage": payload.get("usage", {}),
        }

    def answer(self, question: str) -> dict[str, Any]:
        """Short-answer mode used by accuracy evaluations."""
        prompt = "\u8bf7\u89e3\u51b3\u4e0b\u9762\u7684\u6570\u5b66\u9898\u3002\u53ea\u8f93\u51fa\u6700\u7ec8\u6570\u503c\u7b54\u6848\uff0c\u4e0d\u8981\u8f93\u51fa\u63a8\u7406\u3001\u5355\u4f4d\u6216\u5176\u4ed6\u6587\u5b57\u3002\n\n" + question
        return self._request(prompt)

    def answer_direct(self, prompt: str) -> dict[str, Any]:
        """Send an explicit prompt without the short-answer prefix."""
        return self._request(prompt)
