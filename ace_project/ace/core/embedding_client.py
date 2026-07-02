"""
A.C.E Embedding Client
Wraps Ollama's /api/embeddings endpoint. Used by Semantic Memory for
vector-based retrieval. Swappable embedding model via config -- same
pattern as LLMClient, so a different local backend can be dropped in later.
"""
import logging

import requests

from ace.config import EmbeddingConfig

logger = logging.getLogger("ace.embedding")


class EmbeddingConnectionError(Exception):
    """Raised when A.C.E cannot reach the local embedding model."""


class EmbeddingClient:
    def __init__(self, config: EmbeddingConfig):
        self.config = config
        self._embed_url = f"{self.config.host.rstrip('/')}/api/embeddings"
        self._tags_url = f"{self.config.host.rstrip('/')}/api/tags"

    def health_check(self) -> bool:
        """Confirm the embedding model is pulled locally."""
        try:
            resp = requests.get(self._tags_url, timeout=5)
            resp.raise_for_status()
        except requests.RequestException as e:
            logger.error("Ollama unreachable at %s: %s", self.config.host, e)
            return False

        models = [m.get("name", "") for m in resp.json().get("models", [])]
        target = self.config.model
        return any(m == target or m.split(":")[0] == target.split(":")[0] for m in models)

    def embed(self, text: str) -> list[float]:
        try:
            resp = requests.post(
                self._embed_url,
                json={"model": self.config.model, "prompt": text},
                timeout=self.config.timeout_seconds,
            )
            resp.raise_for_status()
        except requests.RequestException as e:
            raise EmbeddingConnectionError(
                f"Could not reach embedding model '{self.config.model}' at {self.config.host}. "
                f"Run: ollama pull {self.config.model} ({e})"
            ) from e

        embedding = resp.json().get("embedding")
        if not embedding:
            raise EmbeddingConnectionError(f"Empty embedding returned for model '{self.config.model}'.")
        return embedding
