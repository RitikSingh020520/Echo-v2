"""ElevenLabs: speech-to-text (Scribe) aur text-to-speech (PCM)."""
from __future__ import annotations

import io
import wave

import numpy as np
import requests

API = "https://api.elevenlabs.io/v1"
TTS_RATE = 24000


class ElevenError(RuntimeError):
    pass


def _err(r: requests.Response) -> str:
    try:
        j = r.json()
        d = j.get("detail", j)
        if isinstance(d, dict):
            d = d.get("message") or d.get("status") or d
        return f"{r.status_code}: {d}"
    except Exception:
        return f"{r.status_code}: {r.text[:200]}"


def to_wav(audio: np.ndarray, sr: int = 16000) -> bytes:
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


class ElevenLabs:
    def __init__(self, cfg, base: str = API):
        self.cfg = cfg
        self.base = base.rstrip("/")

    @property
    def ready(self) -> bool:
        return self.cfg.voice_ready

    def _h(self):
        return {"xi-api-key": self.cfg.eleven_key}

    def transcribe(self, audio: np.ndarray, sr: int = 16000) -> str:
        if not self.cfg.eleven_key:
            raise ElevenError("ELEVENLABS_API_KEY set nahi hai")
        data = {"model_id": self.cfg.stt_model, "tag_audio_events": "false"}
        if self.cfg.stt_language:
            data["language_code"] = self.cfg.stt_language
        r = requests.post(f"{self.base}/speech-to-text", headers=self._h(), data=data,
                          files={"file": ("speech.wav", to_wav(audio, sr), "audio/wav")}, timeout=45)
        if r.status_code != 200:
            raise ElevenError("STT " + _err(r))
        return (r.json().get("text") or "").strip()

    def tts(self, text: str) -> bytes:
        """Poora PCM (16-bit mono 24 kHz) ek sentence ke liye."""
        if not self.ready:
            raise ElevenError("ElevenLabs key/voice id set nahi hai")
        r = requests.post(f"{self.base}/text-to-speech/{self.cfg.eleven_voice}",
                          params={"output_format": f"pcm_{TTS_RATE}"},
                          headers={**self._h(), "Content-Type": "application/json"},
                          json={"text": text, "model_id": self.cfg.tts_model}, timeout=45)
        if r.status_code != 200:
            raise ElevenError("TTS " + _err(r))
        return r.content
