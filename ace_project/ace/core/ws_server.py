"""
A.C.E WebSocket Server
Bridges the A.C.E Python backend with the Next.js web dashboard.
Runs on ws://localhost:7777 by default (configurable in config.yaml).

Protocol  Server → Client:
  state          Full snapshot on connect (missions, system, weather, activity, preferences)
  system_stats   Live CPU/RAM/disk/battery every 5 s
  missions_update  Mission list every 10 s
  event          Individual activity events (mission step done, agent action, memory write)
  ace_state      'idle' | 'thinking' | 'speaking'
  chat_response  Full text reply to a chat message
  weather        Weather data (fetched once on start, re-fetched every hour)
  briefing       Full morning briefing text

Protocol  Client → Server:
  chat           { text: str }                     → ask A.C.E something
  run_mission    { mission_id: str }               → start/resume mission execution
  get_state      {}                                → request full state re-push
  get_briefing   {}                                → generate and receive briefing now
  get_weather    {}                                → request cached weather data
  remember       { key: str, value: str }          → store a long-term preference
  note           { content: str }                  → save a semantic memory note
"""
import asyncio
import json
import logging
from datetime import datetime
from typing import TYPE_CHECKING, Optional, Set

logger = logging.getLogger("ace.ws_server")

try:
    import websockets
    from websockets.server import WebSocketServerProtocol
    _WS_AVAILABLE = True
except ImportError:
    _WS_AVAILABLE = False
    WebSocketServerProtocol = object
    logger.warning("websockets not installed -- web dashboard disabled. Run: pip install websockets")

if TYPE_CHECKING:
    from ace.config import ACEConfig
    from ace.core.orchestrator import Orchestrator
    from ace.missions.mission_runner import MissionRunner


class ACEWebSocketServer:
    def __init__(
        self,
        config: "ACEConfig",
        orchestrator: "Orchestrator",
        mission_runner: "MissionRunner",
    ) -> None:
        self._config        = config
        self._orchestrator  = orchestrator
        self._runner        = mission_runner
        self._clients: Set  = set()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread        = None
        self._weather_cache: Optional[dict] = None
        self._weather_ts: float = 0.0

    # ── Public ────────────────────────────────────────────────────────

    def start(self) -> None:
        if not _WS_AVAILABLE:
            logger.error("Cannot start WebSocket server -- websockets not installed.")
            return
        import threading
        self._thread = threading.Thread(
            target=self._run_loop, daemon=True, name="ace-ws-server"
        )
        self._thread.start()
        logger.info(
            "WebSocket server starting on ws://%s:%d",
            self._config.websocket.host, self._config.websocket.port,
        )

    def broadcast_event_sync(self, event: dict) -> None:
        """Thread-safe: push an event from synchronous code (mission runner, scheduler)."""
        if self._loop and not self._loop.is_closed() and self._clients:
            asyncio.run_coroutine_threadsafe(
                self._broadcast({"type": "event", "data": event}),
                self._loop,
            )

    # ── Async internals ───────────────────────────────────────────────

    def _run_loop(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._serve())
        except Exception:
            logger.exception("WebSocket server exited unexpectedly.")

    async def _serve(self) -> None:
        host = self._config.websocket.host
        port = self._config.websocket.port
        async with websockets.serve(
            self._handle_client, host, port,
            ping_interval=20, ping_timeout=40,
        ):
            logger.info("WebSocket server live on ws://%s:%d", host, port)
            asyncio.create_task(self._broadcast_loop())
            asyncio.create_task(self._fetch_weather())
            await asyncio.Future()  # run forever

    async def _handle_client(self, ws: WebSocketServerProtocol) -> None:
        self._clients.add(ws)
        logger.info("Dashboard connected (%d clients)", len(self._clients))
        try:
            await self._send_full_state(ws)
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                    await self._dispatch(ws, msg)
                except json.JSONDecodeError:
                    logger.debug("Received non-JSON: %r", raw[:80])
        except Exception:
            pass
        finally:
            self._clients.discard(ws)
            logger.info("Dashboard disconnected (%d clients)", len(self._clients))

    # ── Message dispatcher ────────────────────────────────────────────

    async def _dispatch(self, ws: WebSocketServerProtocol, msg: dict) -> None:
        t = msg.get("type", "")
        d = msg.get("data", {})
        handlers = {
            "chat":         lambda: self._handle_chat(ws, d.get("text", "")),
            "speak_text":   lambda: self._handle_speak_text(ws, d.get("text", "")),
            "run_mission":  lambda: self._handle_run_mission(d.get("mission_id", "")),
            "get_state":    lambda: self._send_full_state(ws),
            "get_briefing": lambda: self._handle_briefing(ws),
            "get_weather":  lambda: self._handle_weather(ws),
            "remember":     lambda: self._handle_remember(d.get("key",""), d.get("value","")),
            "note":         lambda: self._handle_note(d.get("content","")),
        }
        handler = handlers.get(t)
        if handler:
            await handler()
        else:
            logger.debug("Unknown message type: %s", t)

    # ── Handlers ──────────────────────────────────────────────────────

    async def _handle_chat(self, ws: WebSocketServerProtocol, text: str) -> None:
        if not text.strip():
            return

        logger.info("[PIPELINE] chat received: %r", text[:80])

        # 1. Signal thinking
        await ws.send(json.dumps({"type": "ace_state", "data": "thinking"}))
        logger.info("[PIPELINE] ace_state → thinking sent")

        # 2. Generate response
        loop = asyncio.get_event_loop()
        response = await loop.run_in_executor(None, self._orchestrator.think, text)
        logger.info("[PIPELINE] LLM response generated (%d chars)", len(response))

        # 3. Send chat_response FIRST — dashboard needs text even without TTS
        await ws.send(json.dumps({
            "type": "chat_response",
            "data": {"text": response, "user_text": text},
        }))
        logger.info("[PIPELINE] chat_response sent")

        # 4. Always signal speaking so frontend shows the response
        await ws.send(json.dumps({"type": "ace_state", "data": "speaking"}))
        logger.info("[PIPELINE] ace_state → speaking sent")

        # 5. TTS audio (optional — never blocks the response from appearing)
        if self._config.tts.enabled:
            logger.info("[PIPELINE] generating TTS audio...")
            audio_b64 = await loop.run_in_executor(None, self._generate_tts, response)
            if audio_b64:
                await ws.send(json.dumps({
                    "type": "tts_audio",
                    "data": {"audio_b64": audio_b64, "format": "mp3"},
                }))
                logger.info("[PIPELINE] tts_audio sent (%d b64 chars)", len(audio_b64))
            else:
                # Audio failed — tell browser to use Web Speech Synthesis fallback
                await ws.send(json.dumps({
                    "type": "tts_fallback",
                    "data": {"text": response},
                }))
                logger.info("[PIPELINE] tts_fallback sent (edge-tts unavailable)")
        else:
            # TTS disabled — browser should still read using Web Speech Synthesis
            await ws.send(json.dumps({
                "type": "tts_fallback",
                "data": {"text": response},
            }))
            logger.info("[PIPELINE] tts_fallback sent (TTS disabled in config)")

        # 6. Back to idle after a brief pause so frontend can render the speaking state
        await asyncio.sleep(0.3)
        await ws.send(json.dumps({"type": "ace_state", "data": "idle"}))
        logger.info("[PIPELINE] ace_state → idle sent")

    async def _handle_speak_text(self, ws: WebSocketServerProtocol, text: str) -> None:
        """Synthesize arbitrary text and send audio to the requesting client only."""
        if not text.strip() or not self._config.tts.enabled:
            return
        loop = asyncio.get_event_loop()
        audio_b64 = await loop.run_in_executor(None, self._generate_tts, text)
        if audio_b64:
            await ws.send(json.dumps({
                "type": "tts_audio",
                "data": {"audio_b64": audio_b64, "format": "mp3"},
            }))
        else:
            await ws.send(json.dumps({"type": "tts_fallback", "data": {"text": text}}))

    def _generate_tts(self, text: str) -> str | None:
        """Sync: run TTS generation. Executed in a thread-pool executor."""
        from ace.core import tts_engine
        return tts_engine.generate_b64(text)

    async def _handle_run_mission(self, mission_id: str) -> None:
        if not mission_id:
            return
        started = self._runner.start(mission_id)
        await self._broadcast({
            "type": "event",
            "data": self._make_event(
                f"Mission [{mission_id}] {'started' if started else 'already running'}", "mission"
            ),
        })

    async def _handle_briefing(self, ws: WebSocketServerProtocol) -> None:
        from ace.intelligence import briefing as briefing_mod
        loop = asyncio.get_event_loop()
        text = await loop.run_in_executor(
            None, briefing_mod.generate, self._config, self._orchestrator.memory
        )
        await ws.send(json.dumps({"type": "briefing", "data": {"text": text}}))

    async def _handle_weather(self, ws: WebSocketServerProtocol) -> None:
        if self._weather_cache:
            await ws.send(json.dumps({"type": "weather", "data": self._weather_cache}))
        else:
            await self._fetch_weather()
            if self._weather_cache:
                await ws.send(json.dumps({"type": "weather", "data": self._weather_cache}))

    async def _handle_remember(self, key: str, value: str) -> None:
        if not key or not value:
            return
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self._orchestrator.memory.long_term.set, key, value)
        await self._broadcast({"type": "event", "data": self._make_event(f"Memory saved: {key}", "memory")})

    async def _handle_note(self, content: str) -> None:
        if not content:
            return
        loop = asyncio.get_event_loop()
        saved = await loop.run_in_executor(
            None, self._orchestrator.memory.semantic.add, content, "note"
        )
        label = "Note saved" if saved else "Note queued (embedding offline)"
        await self._broadcast({"type": "event", "data": self._make_event(f"{label}: {content[:50]}", "memory")})

    # ── State builder ─────────────────────────────────────────────────

    async def _send_full_state(self, ws: WebSocketServerProtocol) -> None:
        state = await self._build_state()
        await ws.send(json.dumps({"type": "state", "data": state}))

    async def _build_state(self) -> dict:
        from ace.core.system_monitor import snapshot
        missions  = self._orchestrator.memory.project.list_missions()
        prefs     = self._orchestrator.memory.long_term.all()
        activity  = self._orchestrator.agent_log[-20:]

        try:
            snap = snapshot(disk_path=self._config.briefing.disk_path)
            system = {
                "cpu":       round(snap.cpu_percent, 1),
                "ram":       round(snap.ram_percent, 1),
                "disk":      round(snap.disk_percent, 1),
                "battery":   round(snap.battery_percent or 100.0, 1),
                "plugged_in": bool(snap.battery_plugged_in),
            }
        except Exception:
            system = {"cpu": 0, "ram": 0, "disk": 0, "battery": 100, "plugged_in": True}

        return {
            "missions":    missions,
            "preferences": prefs,
            "activity":    activity,
            "system":      system,
            "weather":     self._weather_cache or {},
        }

    # ── Periodic loops ─────────────────────────────────────────────────

    async def _broadcast_loop(self) -> None:
        from ace.core.system_monitor import snapshot
        tick = 0
        while True:
            await asyncio.sleep(5)
            tick += 1
            if not self._clients:
                continue

            # System stats every 5 s
            try:
                snap = snapshot(disk_path=self._config.briefing.disk_path)
                await self._broadcast({
                    "type": "system_stats",
                    "data": {
                        "cpu":       round(snap.cpu_percent, 1),
                        "ram":       round(snap.ram_percent, 1),
                        "disk":      round(snap.disk_percent, 1),
                        "battery":   round(snap.battery_percent or 100.0, 1),
                        "plugged_in": bool(snap.battery_plugged_in),
                    },
                })
            except Exception:
                pass

            # Mission updates every 10 s
            if tick % 2 == 0:
                missions = self._orchestrator.memory.project.list_missions()
                await self._broadcast({"type": "missions_update", "data": {"missions": missions}})

            # Re-fetch weather every hour (720 ticks × 5 s = 3600 s)
            if tick % 720 == 0:
                asyncio.create_task(self._fetch_weather())

    async def _fetch_weather(self) -> None:
        if not self._config.weather.enabled:
            return
        from ace.core.weather_client import WeatherClient, WeatherError
        loop = asyncio.get_event_loop()
        try:
            client = WeatherClient(self._config.weather.city, self._config.weather.timeout_seconds)
            report = await loop.run_in_executor(None, client.fetch)
            self._weather_cache = {
                "city":       report.city,
                "temp_c":     report.temperature_c,
                "feels_like": report.feels_like_c,
                "condition":  report.condition,
                "rain":       report.rain_chance_percent,
                "max_c":      report.temp_max_c,
                "min_c":      report.temp_min_c,
                "wind_kph":   report.wind_kph,
                "humidity":   report.humidity_percent,
            }
            if self._clients:
                await self._broadcast({"type": "weather", "data": self._weather_cache})
        except WeatherError as e:
            logger.warning("Weather fetch failed: %s", e)
            self._weather_cache = {"city": self._config.weather.city, "error": str(e)}
        except Exception:
            logger.exception("Unexpected weather error")

    # ── Helpers ───────────────────────────────────────────────────────

    async def _broadcast(self, message: dict) -> None:
        if not self._clients:
            return
        payload = json.dumps(message)
        dead = set()
        for client in list(self._clients):
            try:
                await client.send(payload)
            except Exception:
                dead.add(client)
        self._clients -= dead

    @staticmethod
    def _make_event(text: str, event_type: str = "system") -> dict:
        return {
            "id":   str(int(datetime.now().timestamp() * 1000)),
            "time": datetime.now().strftime("%H:%M"),
            "text": text,
            "type": event_type,
        }
