"""Bolna: sentence-by-sentence ElevenLabs TTS, prefetch ke saath. Mic bolte waqt pause rehta hai."""
from __future__ import annotations

import logging
import queue
import re
import subprocess
import sys
import threading
import time

from .audio_io import Player
from .eleven import ElevenError, ElevenLabs, TTS_RATE

log = logging.getLogger("echo.voice")
_SENT = re.compile(r"(?<=[.!?।])\s+|\n+")


def clean_for_speech(text: str, limit: int = 600) -> str:
    t = re.sub(r"```.*?```", " ", text, flags=re.S)
    t = re.sub(r"https?://\S+", " link ", t)
    t = re.sub(r"[*_#`>|~]+", " ", t)
    t = re.sub(r"^\s*[-•]\s+", "", t, flags=re.M)
    t = re.sub(r"[\U0001F000-\U0001FAFF☀-➿]", "", t)
    t = " ".join(t.split())
    if len(t) > limit:
        cut = max(t.rfind(". ", 0, limit), t.rfind("? ", 0, limit), t.rfind("! ", 0, limit))
        t = t[: cut + 1] if cut > 80 else t[:limit]
    return t


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENT.split(text) if p and p.strip()]
    out: list[str] = []
    for p in parts:  # bahut chhote tukde jodo
        if out and len(out[-1]) < 25:
            out[-1] += " " + p
        else:
            out.append(p)
    return out


class Voice:
    def __init__(self, cfg, eleven: ElevenLabs, on_speaking, emit, on_level=None, player=None):
        self.cfg, self.eleven = cfg, eleven
        self.on_speaking = on_speaking          # callable(bool)
        self.emit = emit
        self.player = player or Player(on_level)
        self.enabled = True
        self._gen = 0
        self._text_q: queue.Queue = queue.Queue()
        self._audio_q: queue.Queue = queue.Queue(maxsize=3)
        self._pending = 0
        self._lock = threading.Lock()
        self._warned = False
        threading.Thread(target=self._synth_loop, daemon=True).start()
        threading.Thread(target=self._play_loop, daemon=True).start()

    # ---- public ----
    def say(self, text: str) -> None:
        if not self.enabled:
            return
        text = clean_for_speech(text)
        if not text:
            return
        parts = split_sentences(text)
        with self._lock:
            if self._pending == 0:
                self.on_speaking(True)
            self._pending += len(parts)
            gen = self._gen
        for p in parts:
            self._text_q.put((gen, p))

    def stop(self) -> None:
        with self._lock:
            self._gen += 1
        self.player.stop()
        for q in (self._text_q, self._audio_q):
            try:
                while True:
                    q.get_nowait()
            except queue.Empty:
                pass
        with self._lock:
            self._pending = 0
        self.on_speaking(False)

    @property
    def busy(self) -> bool:
        return self._pending > 0

    # ---- workers ----
    def _done_one(self):
        with self._lock:
            self._pending = max(0, self._pending - 1)
            idle = self._pending == 0
        if idle:
            time.sleep(0.35)  # echo tail
            with self._lock:
                if self._pending == 0:
                    self.on_speaking(False)

    def _synth_loop(self):
        while True:
            gen, sent = self._text_q.get()
            if gen != self._gen:
                continue
            try:
                pcm = self.eleven.tts(sent)
                self._audio_q.put((gen, pcm, sent))
            except Exception as e:  # ElevenError, network
                self._warn(str(e))
                self._audio_q.put((gen, None, sent))

    def _play_loop(self):
        while True:
            gen, pcm, sent = self._audio_q.get()
            if gen == self._gen:
                try:
                    if pcm:
                        self.player.play_pcm(pcm, TTS_RATE)
                    else:
                        self._fallback(sent)
                except Exception as e:
                    self._warn(f"playback: {e}")
            self._done_one()

    def _warn(self, msg: str):
        log.warning("voice: %s", msg)
        if not self._warned:
            self._warned = True
            self.emit("notice", level="warn", text=f"Awaaz (ElevenLabs) fail: {msg}. Abhi text/Windows voice se kaam chalega.")

    def _fallback(self, sentence: str):
        """ElevenLabs na chale to Windows ki apni awaaz (Hindi nahi, English theek)."""
        if sys.platform != "win32":
            return
        safe = sentence.replace("'", " ").replace('"', " ")
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{safe}')"],
                       timeout=60, check=False, creationflags=0x08000000)
