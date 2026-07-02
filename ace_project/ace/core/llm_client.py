"""
A.C.E LLM Client
Thin, model-agnostic wrapper around Ollama's /api/chat endpoint.
Swapping models (llama3.1, qwen2.5, mistral, deepseek-coder, etc.) is a
config change only -- no code change. A different local backend (LM Studio,
llama.cpp server) can be added later by writing a class with this same
interface and swapping it in at the Orchestrator level.
"""
import json
import logging
from typing import Iterator, Optional

import requests

from ace.config import LLMConfig

logger = logging.getLogger("ace.llm")


class LLMConnectionError(Exception):
    """Raised when A.C.E cannot reach the local LLM backend."""


class LLMClient:
    def __init__(self, config: LLMConfig):
        self.config = config
        self._chat_url = f"{self.config.host.rstrip('/')}/api/chat"
        self._tags_url = f"{self.config.host.rstrip('/')}/api/tags"

    def health_check(self) -> bool:
        """Confirm Ollama is running and the configured model is pulled."""
        try:
            resp = requests.get(self._tags_url, timeout=5)
            resp.raise_for_status()
        except requests.RequestException as e:
            logger.error("Ollama unreachable at %s: %s", self.config.host, e)
            return False

        models = [m.get("name", "") for m in resp.json().get("models", [])]
        # Ollama tags can include/omit the ":latest" suffix -- compare loosely
        target = self.config.model
        match = any(m == target or m.split(":")[0] == target.split(":")[0] for m in models)

        if not match:
            logger.warning(
                "Model '%s' not found locally. Available: %s. Run: ollama pull %s",
                target, models, target,
            )
            return False
        return True

    def chat(self, messages: list[dict], stream: Optional[bool] = None) -> Iterator[str]:
        """
        Send a conversation to the local model, yield response text chunks.
        `messages` is the standard [{"role": "system"|"user"|"assistant", "content": str}] format.
        """
        use_stream = self.config.stream if stream is None else stream
        payload = {
            "model": self.config.model,
            "messages": messages,
            "stream": use_stream,
            "options": {
                "temperature": self.config.temperature,
                "num_predict": self.config.max_tokens,
            },
        }

        try:
            resp = requests.post(
                self._chat_url,
                json=payload,
                stream=use_stream,
                timeout=self.config.timeout_seconds,
            )
            resp.raise_for_status()
        except requests.RequestException as e:
            raise LLMConnectionError(
                f"Could not reach local LLM at {self.config.host}. Is Ollama running? ({e})"
            ) from e

        if use_stream:
            for line in resp.iter_lines():
                if not line:
                    continue
                chunk = json.loads(line)
                content = chunk.get("message", {}).get("content", "")
                if content:
                    yield content
                if chunk.get("done"):
                    break
        else:
            data = resp.json()
            yield data.get("message", {}).get("content", "")

    def chat_complete(self, messages: list[dict]) -> str:
        """Non-streaming convenience wrapper -- returns the full response as one string."""
        return "".join(self.chat(messages, stream=False))
