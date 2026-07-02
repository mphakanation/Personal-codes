"""
A.C.E Auto-Learn
After a conversation turn, asks the LLM whether anything durable and worth
remembering was mentioned (a preference, a standing fact, an explicit
instruction to remember something). Runs on a background daemon thread so
it never blocks the next prompt. Disable via config.yaml: memory.auto_learn: false
"""
import json
import logging
import threading

from ace.core.llm_client import LLMClient, LLMConnectionError
from ace.memory.long_term_memory import LongTermMemory
from ace.memory.semantic_memory import SemanticMemory

logger = logging.getLogger("ace.auto_learn")

EXTRACTION_PROMPT = """You extract durable long-term facts from a single conversation turn.
Respond with ONLY raw JSON, no markdown, no preamble, in this exact shape:
{{"should_remember": true, "key": "short_snake_case_key", "value": "the fact, as a short standalone sentence"}}

Only set should_remember to true for things worth recalling weeks from now: stable \
preferences, standing facts about the user's setup or projects, or explicit instructions \
to remember something. NOT small talk, NOT one-off questions, NOT anything trivial.

User said: {user_text}
Assistant replied: {assistant_text}"""


def _run(
    llm: LLMClient,
    long_term: LongTermMemory,
    semantic: SemanticMemory,
    user_text: str,
    assistant_text: str,
) -> None:
    prompt = EXTRACTION_PROMPT.format(user_text=user_text, assistant_text=assistant_text)
    try:
        raw = llm.chat_complete([{"role": "user", "content": prompt}])
    except LLMConnectionError as e:
        logger.debug("Auto-learn skipped, LLM unavailable: %s", e)
        return

    raw = raw.strip()
    for fence in ("```json", "```"):
        if raw.startswith(fence):
            raw = raw[len(fence):]
        if raw.endswith("```"):
            raw = raw[: -len("```")]
    raw = raw.strip()

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.debug("Auto-learn: could not parse extraction output: %r", raw)
        return

    if not isinstance(data, dict):
        logger.debug("Auto-learn: extraction output was not a JSON object: %r", raw)
        return

    if not data.get("should_remember"):
        return

    key = str(data.get("key", "")).strip()
    value = str(data.get("value", "")).strip()
    if not key or not value:
        return

    long_term.set(key, value)
    semantic.add(f"{key}: {value}", category="preference")
    logger.info("Auto-learned: %s = %s", key, value)


def _run_safe(
    llm: LLMClient,
    long_term: LongTermMemory,
    semantic: SemanticMemory,
    user_text: str,
    assistant_text: str,
) -> None:
    """Wraps _run() so nothing it does can ever take down the background thread silently."""
    try:
        _run(llm, long_term, semantic, user_text, assistant_text)
    except Exception:
        logger.exception("Auto-learn background extraction failed unexpectedly.")


def extract_async(
    llm: LLMClient,
    long_term: LongTermMemory,
    semantic: SemanticMemory,
    user_text: str,
    assistant_text: str,
) -> None:
    """Fire-and-forget: runs extraction on a daemon thread, never blocks the caller."""
    thread = threading.Thread(
        target=_run_safe,
        args=(llm, long_term, semantic, user_text, assistant_text),
        daemon=True,
    )
    thread.start()
