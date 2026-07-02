"""
A.C.E TTS Engine
Uses Microsoft Edge's neural TTS via the edge-tts library.
Voice: en-GB-RyanNeural -- British male, calm, clear, professional.
The closest freely available match to JARVIS.

No API key, no account. edge-tts calls Microsoft's Edge read-aloud
endpoint, which is free and doesn't require authentication. The only
requirement is an internet connection when A.C.E speaks.

For fully offline TTS, swap generate() with a piper or kokoro
implementation -- the interface (text in, bytes out) stays the same.
"""
import asyncio
import base64
import logging

logger = logging.getLogger("ace.tts")

JARVIS_VOICE = "en-GB-RyanNeural"

# Tuned to sound authoritative and calm, not rushed or robotic.
# Rate: -10% slower than default. Pitch: -4Hz lower. Volume: +10%.
JARVIS_RATE   = "-10%"
JARVIS_PITCH  = "-4Hz"
JARVIS_VOLUME = "+10%"

# Hard cap: very long responses are truncated for TTS to avoid
# 30-second audio clips. A.C.E summarizes naturally anyway.
TTS_MAX_CHARS = 600

_AVAILABLE: bool | None = None   # None = not yet checked


def is_available() -> bool:
    """Return True if edge-tts is importable."""
    global _AVAILABLE
    if _AVAILABLE is not None:
        return _AVAILABLE
    try:
        import edge_tts  # noqa
        _AVAILABLE = True
    except ImportError:
        _AVAILABLE = False
    return _AVAILABLE


async def generate_async(
    text: str,
    voice:  str = JARVIS_VOICE,
    rate:   str = JARVIS_RATE,
    pitch:  str = JARVIS_PITCH,
    volume: str = JARVIS_VOLUME,
) -> bytes | None:
    """
    Async: synthesize text → MP3 bytes.
    Returns None on any error (network, quota, etc.) so callers
    can fall back gracefully instead of crashing.
    """
    if not is_available():
        logger.warning("edge-tts not installed -- TTS disabled.")
        return None

    # Sanitise: strip markdown that sounds terrible when spoken aloud
    clean = _clean_for_speech(text[:TTS_MAX_CHARS])
    if not clean.strip():
        return None

    try:
        import edge_tts
        communicate = edge_tts.Communicate(clean, voice, rate=rate, pitch=pitch, volume=volume)
        chunks: list[bytes] = []
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                chunks.append(chunk["data"])
        audio = b"".join(chunks)
        logger.debug("TTS generated %d bytes for %d chars", len(audio), len(clean))
        return audio
    except Exception as e:
        logger.warning("TTS synthesis failed: %s", e)
        return None


def generate_b64(text: str) -> str | None:
    """
    Sync wrapper: run generate_async in a fresh event loop.
    Returns base64-encoded MP3 string, or None on failure.
    Used from the WebSocket server's executor thread.
    """
    try:
        loop = asyncio.new_event_loop()
        audio = loop.run_until_complete(generate_async(text))
        loop.close()
        if audio is None:
            return None
        return base64.b64encode(audio).decode("utf-8")
    except Exception as e:
        logger.warning("TTS generate_b64 failed: %s", e)
        return None


def _clean_for_speech(text: str) -> str:
    """Strip markdown symbols that sound bad when read aloud."""
    import re
    text = re.sub(r"\*{1,3}(.*?)\*{1,3}", r"\1", text)   # bold/italic
    text = re.sub(r"`{1,3}.*?`{1,3}", "", text)            # inline code
    text = re.sub(r"#+\s*", "", text)                       # headings
    text = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)  # links
    text = re.sub(r"[-*]\s+", "", text)                     # bullets
    text = re.sub(r"\n{2,}", ". ", text)                    # paragraph breaks
    text = re.sub(r"\s+", " ", text).strip()
    return text
