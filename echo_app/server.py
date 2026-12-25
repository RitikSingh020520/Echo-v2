"""FastAPI server: UI + WebSocket. Sirf localhost; Origin/Host check (kisi website se laptop control na ho sake)."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import threading
import time
from pathlib import Path

import psutil
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .actions import system_snapshot
from .assistant import Echo

log = logging.getLogger("echo.server")


class Hub:
    def __init__(self):
        self.clients: set[WebSocket] = set()
        self.loop: asyncio.AbstractEventLoop | None = None

    def emit(self, type_: str, data: dict):
        """Kisi bhi thread se."""
        if not self.loop or not self.clients:
            return
        msg = json.dumps({"type": type_, **data}, ensure_ascii=False, default=str)
        asyncio.run_coroutine_threadsafe(self._send(msg), self.loop)

    async def _send(self, msg: str):
        for ws in list(self.clients):
            try:
                await ws.send_text(msg)
            except Exception:
                self.clients.discard(ws)


def allowed_hosts(port: int) -> set[str]:
    return {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}


def origin_ok(origin: str | None, host: str | None, port: int) -> bool:
    ok = allowed_hosts(port)
    if host is None or host.lower() not in ok:
        return False                      # DNS-rebinding se bachav
    if origin is None:
        return True                       # non-browser client (localhost par hi bind hai)
    return origin.lower() in {f"http://{h}" for h in ok}


def create_app(cfg, echo: Echo | None = None, hub: Hub | None = None) -> FastAPI:
    hub = hub or Hub()
    echo = echo or Echo(cfg, hub.emit)
    echo._emit = hub.emit
    @contextlib.asynccontextmanager
    async def lifespan(_app):
        hub.loop = asyncio.get_running_loop()
        threading.Thread(target=_telemetry, daemon=True).start()
        yield

    app = FastAPI(title="Echo", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.echo, app.state.hub = echo, hub

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if not origin_ok(request.headers.get("origin"), request.headers.get("host"), cfg.port):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        resp: Response = await call_next(request)
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self' ws://127.0.0.1:%d ws://localhost:%d" % (cfg.port, cfg.port)
        return resp

    def _telemetry():
        last = psutil.net_io_counters()
        psutil.cpu_percent(interval=None)
        while True:
            time.sleep(2)
            try:
                s = system_snapshot()
                now = psutil.net_io_counters()
                s["up"], s["down"] = round((now.bytes_sent - last.bytes_sent) / 2048, 1), round((now.bytes_recv - last.bytes_recv) / 2048, 1)
                last = now
                hub.emit("telemetry", s)
            except Exception:
                log.debug("telemetry", exc_info=True)

    @app.get("/")
    async def index():
        return FileResponse(cfg.ui_dir / "index.html")

    @app.get("/api/health")
    async def health():
        return {"ok": True, "name": "echo"}

    @app.get("/api/snapshot")
    async def snapshot():
        return echo.snapshot()

    app.mount("/static", StaticFiles(directory=cfg.ui_dir), name="static")

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        if not origin_ok(ws.headers.get("origin"), ws.headers.get("host"), cfg.port):
            await ws.close(code=1008)
            return
        await ws.accept()
        hub.loop = asyncio.get_running_loop()
        hub.clients.add(ws)
        await ws.send_text(json.dumps({"type": "snapshot", **echo.snapshot()}, ensure_ascii=False, default=str))
        try:
            while True:
                msg = json.loads(await ws.receive_text())
                await asyncio.get_running_loop().run_in_executor(None, _handle, msg)
        except WebSocketDisconnect:
            pass
        except Exception:
            log.exception("ws")
        finally:
            hub.clients.discard(ws)

    def _handle(m: dict):
        t = m.get("type")
        if t == "text":
            echo.handle_text(str(m.get("text", ""))[:2000])
        elif t == "action":
            echo.run_tool_direct(str(m.get("tool", "")), m.get("args") or {})
        elif t == "approve":
            echo.resolve_pending(str(m.get("id")), bool(m.get("ok")), "text")
        elif t == "stop":
            echo.scroller.stop()
            echo.voice.stop()
        elif t == "mic":
            (echo.start_mic if m.get("on") else echo.stop_mic)()
            echo.emit("snapshot", **echo.snapshot())
        elif t == "speak":
            echo.voice.enabled = bool(m.get("on"))
            if not echo.voice.enabled:
                echo.voice.stop()
            echo.emit("snapshot", **echo.snapshot())
        elif t == "sleep":
            echo.sleeping = bool(m.get("on"))
            echo._update_status()
        elif t == "enroll":
            echo.start_enroll()
        elif t == "reset_voice":
            echo.gate.reset()
            echo.emit("snapshot", **echo.snapshot())
        elif t == "mine":
            echo.mark_mine(int(m.get("id", 0)))
        elif t == "threshold":
            v = float(m.get("value", 0))
            echo.cfg.speaker_threshold = 0.0 if v <= 0 else max(0.2, min(0.9, v))
            echo.emit("snapshot", **echo.snapshot())
        elif t == "mode":
            if m.get("value") in ("wake", "always"):
                echo.cfg.listen_mode = m["value"]
                echo.emit("snapshot", **echo.snapshot())
        elif t == "forget":
            echo.mem.forget(str(m.get("key", "")))
            echo.emit("snapshot", **echo.snapshot())
        elif t == "del_routine":
            echo.mem.delete_routine(str(m.get("name", "")))
            echo.emit("snapshot", **echo.snapshot())
        elif t == "del_alias":
            echo.mem.delete_alias(str(m.get("name", "")))
            echo.emit("snapshot", **echo.snapshot())
        elif t == "cancel_task":
            echo.tasks.cancel(int(m.get("id", 0)))
        elif t == "ping":
            pass

    return app
