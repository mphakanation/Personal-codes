"""
A.C.E Semantic Memory
Vector-based retrieval over freeform notes and learned facts. Brute-force
cosine similarity over a SQLite-backed store -- fine at personal-use scale
(hundreds to low thousands of entries). Swap in a proper ANN index later
if this ever needs to scale past that.
"""
import json
import logging
from datetime import datetime, timezone

import numpy as np

from ace.core.embedding_client import EmbeddingClient, EmbeddingConnectionError
from ace.memory.db import MemoryDB

logger = logging.getLogger("ace.semantic_memory")


class SemanticMemory:
    def __init__(self, db: MemoryDB, embedding_client: EmbeddingClient):
        self._db = db
        self._embed = embedding_client

    def add(self, content: str, category: str = "note") -> bool:
        """Embed and store a piece of text. Returns False if the embedding model is unavailable."""
        content = content.strip()
        if not content:
            return False
        try:
            vector = self._embed.embed(content)
        except EmbeddingConnectionError as e:
            logger.warning("Semantic memory add skipped (embedding unavailable): %s", e)
            return False

        now = datetime.now(timezone.utc).isoformat()
        with self._db.lock:
            self._db.conn.execute(
                "INSERT INTO semantic_memories (content, category, embedding, created_at) VALUES (?, ?, ?, ?)",
                (content, category, json.dumps(vector), now),
            )
            self._db.conn.commit()
        return True

    def search(self, query: str, top_k: int = 3) -> list:
        """Return the top_k most similar stored memories to the query, highest similarity first."""
        try:
            query_vec = np.array(self._embed.embed(query), dtype=np.float32)
        except EmbeddingConnectionError as e:
            logger.warning("Semantic search skipped (embedding unavailable): %s", e)
            return []

        rows = self._db.conn.execute(
            "SELECT content, category, embedding, created_at FROM semantic_memories"
        ).fetchall()
        if not rows:
            return []

        query_norm = np.linalg.norm(query_vec)
        if query_norm == 0:
            return []

        scored = []
        for content, category, embedding_json, created_at in rows:
            vec = np.array(json.loads(embedding_json), dtype=np.float32)
            denom = np.linalg.norm(vec) * query_norm
            similarity = float(np.dot(query_vec, vec) / denom) if denom else 0.0
            scored.append(
                {"content": content, "category": category, "created_at": created_at, "score": similarity}
            )

        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:top_k]
