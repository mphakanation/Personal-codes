"""
A.C.E Session Memory (placeholder)
Holds active conversation context only -- bounded so it never grows
unbounded across a long session. Long-term, project, and semantic memory
are built in a later pass and will plug into the Orchestrator the same way
this does, so this interface (add / as_list / clear) is deliberately the
shape future memory tiers will follow.
"""
from collections import deque


class SessionMemory:
    def __init__(self, limit: int = 20):
        self._limit = limit
        self._messages: deque = deque(maxlen=limit)

    def add(self, role: str, content: str) -> None:
        self._messages.append({"role": role, "content": content})

    def as_list(self) -> list:
        return list(self._messages)

    def clear(self) -> None:
        self._messages.clear()

    def __len__(self) -> int:
        return len(self._messages)
