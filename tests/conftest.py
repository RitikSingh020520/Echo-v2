import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class Mock:
    """Nakli xAI + ElevenLabs server."""

    def __init__(self):
        self.transcript = "Echo hello"
        self.seen: list[dict] = []
        self.srv = HTTPServer(("127.0.0.1", 0), self._handler())
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    @property
    def base(self):
        return f"http://127.0.0.1:{self.port}"

    def _handler(self):
        mock = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def _json(self, obj, code=200):
                b = json.dumps(obj).encode()
                self.send_response(code); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0)); raw = self.rfile.read(n)
                path = self.path
                mock.seen.append({"path": path, "auth": self.headers.get("Authorization"), "xi": self.headers.get("xi-api-key"),
                                  "ctype": self.headers.get("Content-Type", ""), "raw": raw})
                if path.startswith("/v1/chat/completions"):
                    body = json.loads(raw)
                    if self.headers.get("Authorization") != "Bearer xai-test":
                        return self._json({"error": {"message": "bad key"}}, 401)
                    return self._json({"choices": [{"message": mock.script(body["messages"], body.get("tools"))}]})
                if path.startswith("/v1/responses"):
                    body = json.loads(raw)
                    msgs = []
                    for it in body["input"]:
                        if it.get("type") == "function_call_output":
                            msgs.append({"role": "tool", "content": it["output"]})
                        elif it.get("type") == "function_call":
                            continue
                        else:
                            msgs.append(it)
                    m = mock.script(msgs, body.get("tools"))
                    out = []
                    if m.get("content"):
                        out.append({"type": "message", "content": [{"type": "output_text", "text": m["content"]}]})
                    for tc in m.get("tool_calls", []):
                        out.append({"type": "function_call", "call_id": tc["id"], "name": tc["function"]["name"], "arguments": tc["function"]["arguments"]})
                    return self._json({"output": out})
                if path.startswith("/v1/speech-to-text"):
                    if self.headers.get("xi-api-key") != "el-test":
                        return self._json({"detail": {"message": "invalid key"}}, 401)
                    return self._json({"text": mock.transcript, "language_code": "hin"})
                if path.startswith("/v1/text-to-speech/"):
                    if self.headers.get("xi-api-key") != "el-test":
                        return self._json({"detail": {"message": "invalid key"}}, 401)
                    pcm = (np.zeros(2400, dtype=np.int16)).tobytes()
                    self.send_response(200); self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(len(pcm))); self.end_headers(); self.wfile.write(pcm); return
                self._json({"error": "nope"}, 404)

        return H

    # scripted "Grok"
    def script(self, messages, tools):
        def call(name, args, i="c1"):
            return {"content": None, "tool_calls": [{"id": i, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}
        last = messages[-1]
        sysmsg = messages[0]["content"] if messages[0]["role"] == "system" else ""
        if last["role"] == "tool":
            return {"content": "Done: " + str(last["content"])[:60]}
        u = str(last.get("content", "")).lower()
        if "extract" in sysmsg.lower() or "json list" in sysmsg.lower() or "sirf json" in sysmsg.lower():
            return {"content": '[{"key":"favourite channel","value":"snax gaming"},{"key":"gmail password","value":"hunter2"}]'}
        if "background" in u and "bg worker" not in sysmsg:
            return call("start_background_task", {"goal": "AI news summary"})
        if "background worker" in sysmsg.lower() or "background worker" in sysmsg:
            return {"content": "Summary ready: 3 points."} if last["role"] == "user" else {"content": "x"}
        if "youtube" in u:
            return call("play_youtube", {"query": "snax gaming", "volume": 80})
        if "delete" in u:
            return call("delete_file", {"path": "/home/claude/echo/data/zzz.txt"})
        if "likh" in u:
            return call("show_text", {"title": "Note", "content": "Long text here"})
        if "remember" in u or "yaad" in u:
            c = call("remember_fact", {"key": "favourite game", "value": "valorant"})
            c["content"] = "Theek hai, yaad rakhta hoon."
            return c
        return {"content": "Namaste, boliye."}


@pytest.fixture()
def mock():
    return Mock()


@pytest.fixture()
def cfg(tmp_path, mock, monkeypatch):
    from echo_app.config import Config
    c = Config(xai_key="xai-test", xai_base=mock.base + "/v1", eleven_key="el-test", eleven_voice="VOICE123",
               eleven_base=mock.base + "/v1", dry=True, speaker_lock=False, data_dir=tmp_path / "data",
               model_dir=Path(__file__).resolve().parent.parent / "models", ui_dir=Path(__file__).resolve().parent.parent / "ui",
               listen_mode="wake", port=8765)
    c.data_dir.mkdir(parents=True, exist_ok=True)
    return c


class FakePlayer:
    def __init__(self):
        self.played = []

    def stop(self): pass

    def beep(self): self.played.append("beep")

    def play_pcm(self, pcm, sr=24000):
        self.played.append(len(pcm))


@pytest.fixture()
def echo(cfg):
    from echo_app.assistant import Echo
    events = []
    e = Echo(cfg, lambda t, d: events.append((t, d)))
    e.voice.player = FakePlayer()
    e.events = events
    return e
