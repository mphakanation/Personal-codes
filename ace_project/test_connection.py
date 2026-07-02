"""
Standalone setup check: confirms Ollama is reachable and both the chat
model and embedding model are pulled. Run this right after installing
Ollama, before main.py.

Usage (from project root, venv active):
    python test_connection.py
"""
from ace.config import ACEConfig
from ace.core.embedding_client import EmbeddingClient
from ace.core.llm_client import LLMClient

if __name__ == "__main__":
    config = ACEConfig.load()

    llm = LLMClient(config.llm)
    print(f"Checking Ollama at {config.llm.host} for chat model '{config.llm.model}'...")
    if llm.health_check():
        print("OK -- chat model is available.")
        reply = llm.chat_complete(
            [{"role": "user", "content": "Reply with exactly: A.C.E online."}]
        )
        print(f"Model replied: {reply}")
    else:
        print("FAILED. Likely fixes:")
        print("  1. Make sure Ollama is running (check the system tray icon on Windows).")
        print(f"  2. Pull the model: ollama pull {config.llm.model}")
        print("  3. Confirm config.yaml's llm.host matches where Ollama is listening "
              "(default http://localhost:11434).")

    print()
    embedding = EmbeddingClient(config.embedding)
    print(f"Checking embedding model '{config.embedding.model}'...")
    if embedding.health_check():
        vec = embedding.embed("test")
        print(f"OK -- embedding model is available (vector size: {len(vec)}).")
    else:
        print("FAILED. Semantic memory (notes/recall) will be skipped until you run:")
        print(f"  ollama pull {config.embedding.model}")

