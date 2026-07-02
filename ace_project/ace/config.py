"""
A.C.E Configuration Management
Loads settings from config.yaml (project root) with environment variable
overrides for quick switching without editing files.
"""
import os
from dataclasses import dataclass, field, fields
from pathlib import Path

import yaml

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.yaml"


@dataclass
class LLMConfig:
    provider: str = "ollama"
    model: str = "llama3.1:8b"
    host: str = "http://localhost:11434"
    temperature: float = 0.7
    max_tokens: int = 2048
    timeout_seconds: int = 120
    stream: bool = True


@dataclass
class TTSConfig:
    enabled: bool = True
    voice:   str  = "en-GB-RyanNeural"  # British male neural voice -- closest to JARVIS
    rate:    str  = "-10%"              # slightly slower than default
    pitch:   str  = "-4Hz"             # slightly lower pitch
    volume:  str  = "+10%"             # a touch louder
    auto_speak: bool = True             # speak every A.C.E response when voice mode is active


@dataclass
class WebSocketConfig:
    host: str = "localhost"
    port: int = 7777
    enabled: bool = True


@dataclass
class WeatherConfig:
    city: str = "Johannesburg"        # your city -- Open-Meteo geocodes it automatically
    enabled: bool = True
    timeout_seconds: int = 10


@dataclass
class BriefingConfig:
    enabled: bool = True
    time: str = "08:00"               # 24-hour HH:MM, local time
    disk_path: str = "C:\\"           # path used for disk-usage reading (C:\\ on Windows, / on Linux/macOS)


@dataclass
class MonitorConfig:
    enabled: bool = True
    interval_seconds: int = 60        # how often the background monitor polls system state
    alert_on_high_cpu: bool = True
    alert_on_low_battery: bool = True
    alert_on_low_disk: bool = True


@dataclass
class EmbeddingConfig:
    model: str = "nomic-embed-text"
    host: str = "http://localhost:11434"  # usually same Ollama instance as llm.host
    timeout_seconds: int = 60


@dataclass
class MemoryConfig:
    db_path: str = "data/ace_memory.db"
    auto_learn: bool = True            # background extraction of durable facts after each turn
    semantic_top_k: int = 3            # how many semantic matches to pull into context per turn
    semantic_min_score: float = 0.5    # drop weak/irrelevant matches below this cosine similarity
    max_preferences_in_context: int = 25


@dataclass
class SystemConfig:
    name: str = "A.C.E"
    log_level: str = "INFO"
    log_file: str = "logs/ace.log"
    session_history_limit: int = 20  # messages kept in active context window
    workspace_dir: str = "workspace"  # sandboxed root for all agent file reads/writes


@dataclass
class ACEConfig:
    llm: LLMConfig = field(default_factory=LLMConfig)
    embedding: EmbeddingConfig = field(default_factory=EmbeddingConfig)
    memory: MemoryConfig = field(default_factory=MemoryConfig)
    system: SystemConfig = field(default_factory=SystemConfig)
    weather: WeatherConfig = field(default_factory=WeatherConfig)
    briefing: BriefingConfig = field(default_factory=BriefingConfig)
    monitor: MonitorConfig = field(default_factory=MonitorConfig)
    websocket: WebSocketConfig = field(default_factory=WebSocketConfig)
    tts: TTSConfig = field(default_factory=TTSConfig)

    @classmethod
    def load(cls, path: Path = DEFAULT_CONFIG_PATH) -> "ACEConfig":
        data = {}
        if path.exists():
            with open(path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}

        llm_data       = _filter_known(data.get("llm", {}), LLMConfig)
        embedding_data = _filter_known(data.get("embedding", {}), EmbeddingConfig)
        memory_data    = _filter_known(data.get("memory", {}), MemoryConfig)
        system_data    = _filter_known(data.get("system", {}), SystemConfig)
        weather_data   = _filter_known(data.get("weather", {}), WeatherConfig)
        briefing_data  = _filter_known(data.get("briefing", {}), BriefingConfig)
        monitor_data   = _filter_known(data.get("monitor", {}), MonitorConfig)
        websocket_data = _filter_known(data.get("websocket", {}), WebSocketConfig)
        tts_data       = _filter_known(data.get("tts", {}), TTSConfig)

        if os.getenv("ACE_LLM_MODEL"):      llm_data["model"]       = os.getenv("ACE_LLM_MODEL")
        if os.getenv("ACE_LLM_HOST"):       llm_data["host"]        = os.getenv("ACE_LLM_HOST")
        if os.getenv("ACE_EMBEDDING_MODEL"):embedding_data["model"] = os.getenv("ACE_EMBEDDING_MODEL")
        if os.getenv("ACE_WEATHER_CITY"):   weather_data["city"]    = os.getenv("ACE_WEATHER_CITY")
        if os.getenv("ACE_WS_PORT"):        websocket_data["port"]  = int(os.getenv("ACE_WS_PORT"))

        return cls(
            llm       = LLMConfig(**llm_data),
            embedding = EmbeddingConfig(**embedding_data),
            memory    = MemoryConfig(**memory_data),
            system    = SystemConfig(**system_data),
            weather   = WeatherConfig(**weather_data),
            briefing  = BriefingConfig(**briefing_data),
            monitor   = MonitorConfig(**monitor_data),
            websocket = WebSocketConfig(**websocket_data),
            tts       = TTSConfig(**tts_data),
        )


def _filter_known(data: dict, dc) -> dict:
    """Drop unknown keys so a stray config.yaml typo doesn't crash startup."""
    known = {f.name for f in fields(dc)}
    return {k: v for k, v in data.items() if k in known}
