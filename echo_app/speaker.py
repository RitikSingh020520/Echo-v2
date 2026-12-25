"""Speaker lock: sirf registered awaaz. sherpa-onnx + WeSpeaker ResNet34 (local, ~26 MB, torch nahi).

Pehchaan kaise sudharti hai:
- enroll: lambe clips ko 2.5 sec ki khidkiyon me todke bahut saare embeddings (naturally chhote commands jaise)
- threshold auto: tumhari apni awaaz ke spread se nikalta hai (leave-one-clip-out)
- 'ye meri thi' / bahut pakke match par naye exemplars judte jaate hain
"""
from __future__ import annotations

import json
import logging
import random
import threading
from pathlib import Path

import numpy as np
import requests

log = logging.getLogger("echo.speaker")
MODEL_NAME = "wespeaker_en_voxceleb_resnet34.onnx"
MODEL_URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/" + MODEL_NAME
SR = 16000
MIN_SEC = 2.0        # isse chhota audio repeat karke verify hota hai
WIN_SEC, HOP_SEC = 2.5, 1.25
MAX_EXEMPLARS = 80


def _unit(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v)
    return v / n if n > 0 else v


def normalize(audio: np.ndarray, target_rms: float = 0.08) -> np.ndarray:
    """Dheemi/tez mic ka farak hatao (embedding aur STT dono ke liye)."""
    a = np.asarray(audio, dtype=np.float32).reshape(-1)
    rms = float(np.sqrt(np.mean(a * a))) if len(a) else 0.0
    if rms < 1e-4:
        return a
    a = a * min(target_rms / rms, 30.0)
    peak = float(np.max(np.abs(a)))
    return a / peak * 0.99 if peak > 0.99 else a


class SpeakerGate:
    def __init__(self, cfg):
        self.cfg = cfg
        self.model_path: Path = cfg.model_dir / MODEL_NAME
        self.store_path: Path = cfg.data_dir / "voiceprint.json"
        self._ex = None
        self._lock = threading.Lock()
        self.centroid: np.ndarray | None = None
        self.exemplars: list[np.ndarray] = []
        self.marked: list[np.ndarray] = []   # user ne 'ye meri thi' kaha
        self.auto_threshold: float = 0.40
        self._load()

    # ---------------- storage ----------------
    def _load(self):
        try:
            d = json.loads(self.store_path.read_text(encoding="utf-8"))
            self.centroid = _unit(np.array(d["centroid"], dtype=np.float32))
            self.exemplars = [_unit(np.array(e, dtype=np.float32)) for e in d.get("exemplars", [])]
            self.marked = [_unit(np.array(e, dtype=np.float32)) for e in d.get("marked", [])]
            self.auto_threshold = float(d.get("threshold", 0.40))
        except (OSError, ValueError, KeyError):
            pass

    def _save(self):
        if self.centroid is None:
            return
        self.store_path.write_text(json.dumps({
            "centroid": [round(float(x), 5) for x in self.centroid],
            "exemplars": [[round(float(x), 5) for x in e] for e in self.exemplars],
            "marked": [[round(float(x), 5) for x in e] for e in self.marked],
            "threshold": round(self.auto_threshold, 3)}), encoding="utf-8")

    @property
    def enrolled(self) -> bool:
        return self.centroid is not None

    @property
    def threshold(self) -> float:
        """Manual (UI/.env) ho to wahi, warna tumhari apni awaaz se nikala hua auto threshold."""
        return self.cfg.speaker_threshold if self.cfg.speaker_threshold > 0 else self.auto_threshold

    # ---------------- model ----------------
    def ensure_model(self) -> None:
        if self.model_path.exists() and self.model_path.stat().st_size > 1_000_000:
            return
        log.info("Speaker model download ho raha hai (~26 MB)...")
        tmp = self.model_path.with_suffix(".part")
        with requests.get(MODEL_URL, stream=True, timeout=60) as r:
            r.raise_for_status()
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 16):
                    f.write(chunk)
        tmp.replace(self.model_path)

    def _extractor(self):
        if self._ex is None:
            import sherpa_onnx
            self.ensure_model()
            c = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(self.model_path), num_threads=2, debug=False, provider="cpu")
            if not c.validate():
                raise RuntimeError("Speaker model config invalid")
            self._ex = sherpa_onnx.SpeakerEmbeddingExtractor(c)
        return self._ex

    def warm_up(self):
        """Pehli command par delay na ho, isliye start par model load kar lo."""
        self.embed(np.random.default_rng(0).standard_normal(SR * 2).astype(np.float32) * 0.05)

    def embed(self, audio: np.ndarray, sr: int = SR) -> np.ndarray:
        a = normalize(audio)
        if len(a) < MIN_SEC * sr:
            a = np.tile(a, int(np.ceil(MIN_SEC * sr / max(1, len(a)))))
        with self._lock:
            ex = self._extractor()
            s = ex.create_stream()
            s.accept_waveform(sample_rate=sr, waveform=a)
            s.input_finished()
            return _unit(np.array(ex.compute(s), dtype=np.float32))

    # ---------------- enroll ----------------
    @staticmethod
    def _windows(clip: np.ndarray, sr: int = SR) -> list[np.ndarray]:
        w, h = int(WIN_SEC * sr), int(HOP_SEC * sr)
        out = [clip[i:i + w] for i in range(0, max(1, len(clip) - w + 1), h)] if len(clip) > w else []
        out = [x for x in out if np.sqrt(np.mean(x * x)) > 0.004]   # sirf awaaz wali khidkiyan
        return out + [clip]

    def enroll(self, clips: list[np.ndarray]) -> dict:
        if len(clips) < 3:
            raise ValueError("kam se kam 3 clips chahiye")
        per_clip = [[self.embed(w) for w in self._windows(c)] for c in clips]
        all_e = [e for g in per_clip for e in g]
        self.centroid = _unit(np.mean(all_e, axis=0))
        # leave-one-clip-out: har clip ko baaki clips ke centroid se jaancho
        scores = []
        for i, g in enumerate(per_clip):
            rest = [e for j, gg in enumerate(per_clip) if j != i for e in gg]
            c = _unit(np.mean(rest, axis=0))
            scores += [float(e @ c) for e in g]
        p10 = float(np.percentile(scores, 10))
        self.auto_threshold = float(min(0.50, max(0.28, p10 - 0.06)))
        # exemplars: har clip ke window embeddings me se kuch alag-alag
        pool = [e for g in per_clip for e in g]
        random.Random(1).shuffle(pool)
        self.exemplars = pool[:30]
        self._save()
        return {"clips": len(clips), "samples": len(all_e), "mean_similarity": round(float(np.mean(scores)), 3),
                "p10": round(p10, 3), "threshold": round(self.auto_threshold, 3)}

    # ---------------- verify / learn ----------------
    def _score_emb(self, e: np.ndarray) -> float:
        if self.centroid is None:
            return 0.0
        s = float(e @ self.centroid)
        if self.exemplars:
            top = sorted((float(e @ x) for x in self.exemplars), reverse=True)[:3]
            s = max(s, float(np.mean(top)))
        if self.marked:   # user ne khud bataya "ye meri thi": ek match kaafi (halka discount ke saath)
            s = max(s, max(float(e @ x) for x in self.marked) - 0.02)
        return s

    def score(self, audio: np.ndarray, sr: int = SR) -> float:
        return self._score_emb(self.embed(audio, sr))

    def verify(self, audio: np.ndarray, sr: int = SR) -> tuple[bool, float, np.ndarray]:
        e = self.embed(audio, sr)
        s = self._score_emb(e)
        return s >= self.threshold, s, e

    def add_exemplar(self, emb: np.ndarray, marked: bool = False) -> None:
        """marked=True: 'Ye meri hi thi' (user ne bataya). Warna pakke match se auto-seekhna."""
        e = _unit(np.asarray(emb, dtype=np.float32))
        if marked:
            self.marked = (self.marked + [e])[-40:]
        else:
            self.exemplars.append(e)
            if len(self.exemplars) > MAX_EXEMPLARS:
                del self.exemplars[random.randrange(0, 30)]   # purane enroll wale kuch hatao, naye rakho
        self._save()

    def reset(self) -> None:
        self.centroid, self.exemplars, self.marked = None, [], []
        if self.store_path.exists():
            self.store_path.unlink()
