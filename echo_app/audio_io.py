"""Mic (VAD + utterance cutter) aur speaker playback."""
from __future__ import annotations

import collections
import logging
import threading
import time
from typing import Callable

import numpy as np

log = logging.getLogger("echo.audio")
SR = 16000
FRAME = 480  # 30 ms


class Segmenter:
    """Pure logic: frames do, poori boli hui baat (utterance) wapas aati hai."""

    def __init__(self, sr=SR, frame=FRAME, start_frames=3, end_silence=0.55, preroll=0.35,
                 max_sec=15.0, min_sec=0.3, abs_min=0.006, mult=3.0):
        self.sr, self.frame = sr, frame
        self.fsec = frame / sr
        self.start_frames = start_frames
        self.end_frames = int(end_silence / self.fsec)
        self.max_frames = int(max_sec / self.fsec)
        self.min_sec = min_sec
        self.abs_min, self.mult = abs_min, mult
        self.pre = collections.deque(maxlen=max(1, int(preroll / self.fsec)) + start_frames)
        self.floor = 0.003
        self.reset()

    def reset(self):
        self.active = False
        self.buf: list[np.ndarray] = []
        self.run = 0
        self.silence = 0
        self.pre.clear()

    @property
    def threshold(self) -> float:
        return max(self.abs_min, self.floor * self.mult)

    def is_speech(self, rms: float) -> bool:
        return rms > self.threshold

    def feed(self, frame: np.ndarray):
        rms = float(np.sqrt(np.mean(frame * frame))) if len(frame) else 0.0
        speech = self.is_speech(rms)
        if not self.active:
            if not speech:  # noise floor sirf shaanti me update
                self.floor = 0.97 * self.floor + 0.03 * min(rms, 0.05)
            self.pre.append(frame)
            self.run = self.run + 1 if speech else 0
            if self.run >= self.start_frames:
                self.active = True
                self.buf = list(self.pre)
                self.silence = 0
            return None
        self.buf.append(frame)
        self.silence = 0 if speech else self.silence + 1
        if self.silence >= self.end_frames or len(self.buf) >= self.max_frames:
            audio = np.concatenate(self.buf)
            self.reset()
            return audio if len(audio) / self.sr >= self.min_sec else None
        return None


class Mic:
    def __init__(self, on_utterance: Callable[[np.ndarray], None], on_level: Callable[[float], None] | None = None,
                 device=None):
        self.on_utterance = on_utterance
        self.on_level = on_level or (lambda x: None)
        self.device = device
        self.seg = Segmenter()
        self.paused = False
        self.segmenting = True
        self._stream = None
        self._cap: list[np.ndarray] | None = None
        self._last_level = 0.0

    @property
    def running(self) -> bool:
        return self._stream is not None

    def start(self):
        if self._stream:
            return
        import sounddevice as sd
        self._stream = sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=FRAME,
                                      device=self.device, callback=self._cb)
        self._stream.start()

    def stop(self):
        if self._stream:
            try:
                self._stream.stop()
                self._stream.close()
            finally:
                self._stream = None
                self.seg.reset()

    def healthy(self) -> bool:
        return bool(self._stream and self._stream.active)

    def set_paused(self, value: bool):
        self.paused = value
        if value:
            self.seg.reset()

    def _cb(self, indata, frames, t, status):
        frame = indata[:, 0].copy()
        if self._cap is not None:
            self._cap.append(frame)
        rms = float(np.sqrt(np.mean(frame * frame)))
        now = time.time()
        if now - self._last_level > 0.06:
            self._last_level = now
            self.on_level(0.0 if self.paused else rms)
        if self.paused or not self.segmenting:
            return
        utt = self.seg.feed(frame)
        if utt is not None:
            self.on_utterance(utt)

    def capture(self, seconds: float) -> np.ndarray:
        """Enrollment ke liye: segmenter band, seedha record."""
        self.segmenting = False
        self._cap = []
        time.sleep(seconds)
        data = np.concatenate(self._cap) if self._cap else np.zeros(0, dtype=np.float32)
        self._cap = None
        self.segmenting = True
        return data


class Player:
    def __init__(self, on_level: Callable[[float], None] | None = None):
        self._stop = threading.Event()
        self.on_level = on_level or (lambda x: None)

    def stop(self):
        self._stop.set()

    def beep(self):
        """Wake-word ka chhota 'haan, sun raha hoon' tone (bolne se tez)."""
        try:
            import sounddevice as sd
            t = np.arange(int(0.11 * 24000)) / 24000
            tone = (np.sin(2 * np.pi * 880 * t) * np.hanning(len(t)) * 0.25).astype(np.float32)
            sd.play(tone, 24000)
        except Exception:
            pass

    def play_pcm(self, pcm: bytes, sr: int = 24000):
        import sounddevice as sd
        self._stop.clear()
        data = np.frombuffer(pcm, dtype=np.int16)
        with sd.OutputStream(samplerate=sr, channels=1, dtype="int16") as s:
            step = sr // 10
            for i in range(0, len(data), step):
                if self._stop.is_set():
                    break
                chunk = data[i:i + step]
                self.on_level(float(np.sqrt(np.mean((chunk.astype(np.float32) / 32768) ** 2))))
                s.write(chunk)
        self.on_level(0.0)
