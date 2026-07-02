"""
A.C.E Pipeline Diagnostic
Run this while python main.py is already running in another terminal.
It connects a raw WebSocket, sends one chat message, and prints every
message it receives back — proving exactly where the pipeline stands.

Usage:
    python diagnose_pipeline.py "What time is it?"
"""
import asyncio, json, sys, time

async def diagnose(message: str) -> None:
    try:
        import websockets
    except ImportError:
        print("[DIAG] websockets not installed — run: pip install websockets")
        return

    url = "ws://localhost:7777"
    print(f"[DIAG] connecting to {url}")
    try:
        async with websockets.connect(url) as ws:
            print("[DIAG] ✓ connected")

            # Listen for the initial state push
            print("[DIAG] waiting for initial state snapshot…")
            state_msg = await asyncio.wait_for(ws.recv(), timeout=5)
            data = json.loads(state_msg)
            print(f"[DIAG] ✓ received: type={data.get('type')}")

            # Send the chat message
            payload = json.dumps({"type": "chat", "data": {"text": message}})
            print(f"[DIAG] → sending: {payload}")
            await ws.send(payload)
            print(f"[DIAG] → sent at {time.strftime('%H:%M:%S')}")

            # Collect all responses for 60 seconds
            print("[DIAG] listening for responses (60 s timeout)…\n")
            deadline = time.time() + 60
            chat_response_received = False

            while time.time() < deadline:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                    msg = json.loads(raw)
                    t   = msg.get("type", "?")
                    d   = msg.get("data", {})

                    if t == "ace_state":
                        print(f"[DIAG] ace_state → {d}")
                    elif t == "chat_response":
                        text = d.get("text", "") if isinstance(d, dict) else str(d)
                        chat_response_received = True
                        print(f"[DIAG] ✓ CHAT RESPONSE RECEIVED ({len(text)} chars):")
                        print(f"         {text[:200]}")
                    elif t == "tts_audio":
                        b64 = d.get("audio_b64","") if isinstance(d, dict) else ""
                        print(f"[DIAG] ✓ tts_audio received ({len(b64)} b64 chars) — audio OK")
                    elif t == "tts_fallback":
                        text = d.get("text","") if isinstance(d, dict) else ""
                        print(f"[DIAG] tts_fallback received — edge-tts unavailable, browser will use Web Speech")
                    elif t in ("system_stats", "missions_update"):
                        pass  # skip noisy periodic updates
                    else:
                        print(f"[DIAG] {t}: {str(d)[:80]}")

                    if t == "ace_state" and d == "idle" and chat_response_received:
                        print("\n[DIAG] ─── Pipeline complete ───")
                        print(f"[DIAG] Result: {'✓ PASS — response received and pipeline is working' if chat_response_received else '✗ FAIL — no chat_response received'}")
                        break

                except asyncio.TimeoutError:
                    continue

            if not chat_response_received:
                print("\n[DIAG] ✗ FAIL — no chat_response received within 60 s")
                print("[DIAG] Check: is Ollama running? (ollama list)")
                print("[DIAG] Check: does python main.py show the message in its terminal?")

    except OSError as e:
        print(f"[DIAG] ✗ CANNOT CONNECT to {url}: {e}")
        print("[DIAG] Fix: start the backend first: python main.py")

if __name__ == "__main__":
    msg = " ".join(sys.argv[1:]) or "Hello A.C.E, confirm you are online."
    asyncio.run(diagnose(msg))
