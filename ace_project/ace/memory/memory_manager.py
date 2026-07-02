"""
A.C.E Memory Manager
Unifies the four memory tiers behind one interface the Orchestrator uses:
  - session     : active conversation context (short-term, in-process)
  - long_term   : durable user preferences (key -> value)
  - project     : mission/task storage and history
  - semantic    : vector-based retrieval over notes and learned facts
"""
import logging
from typing import Optional

from ace.config import ACEConfig
from ace.core.embedding_client import EmbeddingClient
from ace.core.llm_client import LLMClient
from ace.memory import auto_learn
from ace.memory.db import MemoryDB
from ace.memory.long_term_memory import LongTermMemory
from ace.memory.project_memory import ProjectMemory
from ace.memory.semantic_memory import SemanticMemory
from ace.memory.session_memory import SessionMemory

logger = logging.getLogger("ace.memory_manager")


class MemoryManager:
    def __init__(self, config: ACEConfig, llm: LLMClient):
        self._config = config
        self._llm = llm
        self._db = MemoryDB(config.memory.db_path)
        self._embedding = EmbeddingClient(config.embedding)

        self.session = SessionMemory(limit=config.system.session_history_limit)
        self.long_term = LongTermMemory(self._db)
        self.project = ProjectMemory(self._db)
        self.semantic = SemanticMemory(self._db, self._embedding)

    def build_context_block(self, user_text: str) -> Optional[str]:
        """Assemble a compact memory context string to ground the LLM's response, or None if nothing relevant."""
        parts = []

        prefs = self.long_term.all()
        if prefs:
            capped = list(prefs.items())[: self._config.memory.max_preferences_in_context]
            parts.append("Known long-term facts:\n" + "\n".join(f"- {k}: {v}" for k, v in capped))

        related = self.semantic.search(user_text, top_k=self._config.memory.semantic_top_k)
        related = [r for r in related if r["score"] >= self._config.memory.semantic_min_score]
        if related:
            parts.append("Relevant past notes:\n" + "\n".join(f"- {r['content']}" for r in related))

        active_missions = self.project.list_missions(status="in_progress")
        if active_missions:
            parts.append(
                "Active missions:\n"
                + "\n".join(f"- {m['title']} ({m['progress']}%)" for m in active_missions)
            )

        return "\n\n".join(parts) if parts else None

    def after_turn(self, user_text: str, assistant_text: str) -> None:
        """Call after every turn. Fires background auto-learn if enabled in config."""
        if self._config.memory.auto_learn:
            auto_learn.extract_async(self._llm, self.long_term, self.semantic, user_text, assistant_text)

    def close(self) -> None:
        self._db.close()
