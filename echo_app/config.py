from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def _s(name: str, default: str = "") -> str:
    v = os.getenv(name)
    return default if v is None or v.strip() == "" else v.strip()


def _b(name: str, default: bool) -> bool:
    v = os.getenv(name)
    if v is None or v.strip() == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def _f(name: str, default: float) -> float:
    try:
        return float(_s(name, str(default)))
    except ValueError:
        return default


def _i(name: str, default: int) -> int:
    try:
        return int(_s(name, str(default)))
    except ValueError:
        return default


@dataclass
class Config:
    xai_key: str = ""
    xai_model: str = "grok-4.7"
    xai_base: str = "https://api.x.ai/v1"
    xai_style: str = "chat"
    xai_reasoning: str = ""
    yt_mode: str = "background"
    eleven_key: str = ""
    eleven_voice: str = ""
    eleven_base: str = "https://api.elevenlabs.io/v1"
    tts_model: str = "eleven_flash_v2_5"
    stt_model: str = "scribe_v2"
    stt_language: str = ""
    openai_key: str = ""
    openai_model: str = ""
    anthropic_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    owner: str = "boss"
    wake_word: str = "echo"
    listen_mode: str = "wake"
    followup_seconds: float = 20.0
    speaker_lock: bool = True
    speaker_threshold: float = 0.0   # 0 = auto (tumhari awaaz se nikalta hai)
    adapt_voice: bool = True
    auto_listen: bool = True
    notify_speak: bool = True
    allow_shell: bool = False
    host: str = "127.0.0.1"
    port: int = 8765
    history_turns: int = 8
    dry: bool = False  # True = actions sirf log hote hain (testing)
    data_dir: Path = field(default_factory=lambda: ROOT / "data")
    model_dir: Path = field(default_factory=lambda: ROOT / "models")
    ui_dir: Path = field(default_factory=lambda: ROOT / "ui")

    @classmethod
    def load(cls, **overrides) -> "Config":
        load_dotenv(ROOT / ".env")
        c = cls(
            xai_key=_s("XAI_API_KEY"),
            xai_model=_s("XAI_MODEL", "grok-4.7"),
            xai_base=_s("XAI_BASE_URL", "https://api.x.ai/v1").rstrip("/"),
            xai_style=_s("XAI_API_STYLE", "chat").lower(),
            xai_reasoning=_s("XAI_REASONING_EFFORT", "").lower(),
            yt_mode=_s("YT_MODE", "background").lower(),
            eleven_key=_s("ELEVENLABS_API_KEY"),
            eleven_voice=_s("ELEVENLABS_VOICE_ID"),
            tts_model=_s("ELEVENLABS_TTS_MODEL", "eleven_flash_v2_5"),
            stt_model=_s("ELEVENLABS_STT_MODEL", "scribe_v2"),
            stt_language=_s("ELEVENLABS_STT_LANGUAGE"),
            openai_key=_s("OPENAI_API_KEY"),
            openai_model=_s("OPENAI_MODEL"),
            anthropic_key=_s("ANTHROPIC_API_KEY"),
            anthropic_model=_s("ANTHROPIC_MODEL", "claude-sonnet-5-5"),
            owner=_s("OWNER_NAME", "boss"),
            wake_word=_s("WAKE_WORD", "echo").lower(),
            listen_mode=_s("LISTEN_MODE", "wake").lower(),
            followup_seconds=_f("FOLLOWUP_SECONDS", 20.0),
            speaker_lock=_b("SPEAKER_LOCK", True),
            speaker_threshold=_f("SPEAKER_THRESHOLD", 0.0),
            adapt_voice=_b("ADAPT_VOICE", True),
            auto_listen=_b("AUTO_LISTEN", True),
            notify_speak=_b("NOTIFY_SPEAK", True),
            allow_shell=_b("ALLOW_SHELL", False),
            host=_s("HOST", "127.0.0.1"),
            port=_i("PORT", 8765),
        )
        for k, v in overrides.items():
            setattr(c, k, v)
        c.data_dir.mkdir(parents=True, exist_ok=True)
        c.model_dir.mkdir(parents=True, exist_ok=True)
        return c

    # ---- sirf booleans bahar dikhane ke liye; keys kabhi nahi ----
    @property
    def grok_ready(self) -> bool:
        return bool(self.xai_key)

    @property
    def voice_ready(self) -> bool:
        return bool(self.eleven_key and self.eleven_voice)

    @property
    def openai_ready(self) -> bool:
        return bool(self.openai_key and self.openai_model)

    @property
    def anthropic_ready(self) -> bool:
        return bool(self.anthropic_key and self.anthropic_model)
