import json
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from echo_app import actions
from echo_app.server import Hub, create_app
from echo_app.speaker import SpeakerGate

MODEL = Path(__file__).resolve().parent.parent / "models" / "wespeaker_en_voxceleb_resnet34.onnx"


@pytest.fixture(autouse=True)
def _no_network_youtube(monkeypatch):
    monkeypatch.setattr(actions, "yt_first_video", lambda q: ("https://www.youtube.com/watch?v=abcdefghijk", "Test Video"))


def wait(cond, t=5.0):
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def ev(echo, kind):
    return [d for k, d in echo.events if k == kind]


def chat_calls(mock):
    return [r for r in mock.seen if r["path"].startswith("/v1/chat")]


def voice(f0, n, seed, sr=16000):
    r = np.random.default_rng(seed); t = np.arange(int(sr * n)) / sr
    a = sum(np.sin(2 * np.pi * f0 * k * t + r.random() * 6) / k for k in range(1, 12)) * (1 + .5 * np.sin(2 * np.pi * 3 * t))
    return (a / np.abs(a).max() * .3).astype(np.float32)


def test_youtube_fast_path_needs_no_llm(echo, mock):
    echo.handle_text("yt kholkar usper snax gaming lagade 80 voice per")
    assert wait(lambda: ev(echo, "reply"))
    assert not chat_calls(mock)                                   # LLM bilkul nahi
    assert "Test Video" in ev(echo, "reply")[0]["text"] and "80%" in ev(echo, "reply")[0]["text"]


def test_single_llm_round_for_action_tool(echo, mock):
    echo.handle_text("yaad rakho meri favourite game valorant hai")
    assert wait(lambda: ev(echo, "reply"))
    assert len(chat_calls(mock)) == 1                             # tool call + chhota jawab, ek hi round
    assert ev(echo, "reply")[0]["text"].startswith("Theek hai")
    assert echo.mem.facts()[0]["value"] == "valorant"


def test_info_tool_needs_second_round_and_plain_reply(echo, mock):
    echo.handle_text("kuch bhi batao")
    assert wait(lambda: ev(echo, "reply")) and ev(echo, "reply")[0]["text"].startswith("Namaste")


def test_confirm_flow_by_voice_yes(echo, mock):
    Path("/home/claude/echo/data/zzz.txt").write_text("x")
    echo.handle_text("is file ko delete kar de")
    assert wait(lambda: echo.pending.list())
    echo.mock = mock
    mock.transcript = "haan"
    echo._route_voice("haan", False, 0.9)
    assert wait(lambda: any("Ho gaya" in r["text"] for r in ev(echo, "reply")))
    assert not echo.pending.list()


def test_voice_pipeline_wake_gate_and_timing(echo, mock):
    echo.cfg.speaker_lock = False
    mock.transcript = "youtube par lofi laga do volume 40"        # wake word nahi
    echo._process_audio((np.random.default_rng(0).standard_normal(16000) * 0.05).astype(np.float32), time.time())
    assert ev(echo, "ignored") and not ev(echo, "reply")
    mock.transcript = "Ekko, youtube par lofi laga do volume 40"    # STT ne galat likha, phir bhi wake
    echo._process_audio((np.random.default_rng(0).standard_normal(16000) * 0.05).astype(np.float32), time.time())
    assert wait(lambda: ev(echo, "reply") and echo.voice.player.played)
    assert ev(echo, "timing") and ev(echo, "timing")[0]["stt"] is not None
    # follow-up: ab bina "Echo" ke
    mock.transcript = "volume 20"
    n = len(ev(echo, "log"))
    echo._process_audio((np.random.default_rng(1).standard_normal(16000) * 0.05).astype(np.float32), time.time())
    assert wait(lambda: len(ev(echo, "log")) > n)


def test_wake_only_plays_beep(echo, mock):
    echo.cfg.speaker_lock = False
    mock.transcript = "Echo"
    echo._process_audio(np.zeros(16000, dtype=np.float32) + 0.05, time.time())
    assert "beep" in echo.voice.player.played


def test_lock_fails_closed_when_not_enrolled(echo, mock):
    echo.cfg.speaker_lock = True
    mock.transcript = "Echo hello"
    echo._process_audio(np.zeros(16000, dtype=np.float32) + 0.05, time.time())
    assert ev(echo, "notice") and not ev(echo, "transcript")
    assert not [r for r in mock.seen if r["path"].startswith("/v1/speech")]      # STT tak gaya hi nahi


@pytest.mark.skipif(not MODEL.exists(), reason="speaker model nahi hai")
def test_enroll_verify_and_mine_training(echo, mock):
    echo.cfg.speaker_lock = True
    stats = echo.gate.enroll([voice(120, 7, i) for i in range(6)])
    assert stats["samples"] > 6 and 0.28 <= stats["threshold"] <= 0.5
    mock.transcript = "Echo hello"
    echo._process_audio(voice(120, 1.5, 99), time.time())
    assert ev(echo, "heard")[0]["ok"] and ev(echo, "transcript")
    # sakht threshold: doosri awaaz reject -> 'ye meri thi' -> seekh
    echo.cfg.speaker_threshold = 0.9
    echo.events.clear()
    clip = voice(210, 1.5, 7)
    echo._process_audio(clip, time.time())
    h = ev(echo, "heard")[0]
    assert not h["ok"] and not ev(echo, "transcript")
    echo.mark_mine(h["id"])
    echo._process_audio(clip, time.time())
    assert ev(echo, "heard")[-1]["ok"]
    # save/load: seekha hua yaad rehta hai
    assert len(SpeakerGate(echo.cfg).marked) == 1


def test_background_task_runs_and_notifies(echo, mock):
    echo.handle_text("background me AI news ka summary bana do")
    assert wait(lambda: any(t["status"] == "done" for t in echo.mem.tasks()), 8)
    assert "Summary ready" in echo.mem.tasks()[0]["result"]
    assert any("Task #" in n["text"] for n in ev(echo, "notice"))


def test_server_origin_guard_and_ws(cfg, mock):
    hub = Hub()
    app = create_app(cfg, hub=hub)
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    assert c.get("/api/health").json()["name"] == "echo"
    assert c.get("/api/health", headers={"Origin": "https://evil.example"}).status_code == 403
    assert c.get("/api/health", headers={"Host": "evil.example"}).status_code == 403
    assert "ECHO" in c.get("/").text and c.get("/static/echo.js").status_code == 200
    with c.websocket_connect("/ws", headers={"Origin": "http://127.0.0.1:8765", "Host": "127.0.0.1:8765"}) as ws:
        snap = ws.receive_json()
        assert snap["type"] == "snapshot" and snap["providers"]["grok"] and "xai-test" not in json.dumps(snap)
        ws.send_json({"type": "text", "text": "kuch bhi batao"})
        got = []
        for _ in range(12):
            m = ws.receive_json(); got.append(m["type"])
            if m["type"] == "reply":
                break
        assert "reply" in got
    with pytest.raises(Exception):
        with c.websocket_connect("/ws", headers={"Origin": "https://evil.example", "Host": "127.0.0.1:8765"}):
            pass
