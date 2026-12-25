"""Echo.  Normal: pythonw run_echo.py --background  (login par apne aap, bina window)
   --show   : chal raha Echo ka window kholo     --type : sirf terminal      --dry : actions sirf dikhao
   --no-mic : bina mic                           --enroll : terminal se awaaz register"""
import argparse
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from logging.handlers import RotatingFileHandler

import requests

from echo_app.config import Config


def open_ui(url: str):
    """Edge/Chrome app-window; warna normal browser."""
    if sys.platform == "win32":
        for exe in ("msedge", "chrome"):
            if exe == "msedge" or shutil.which(exe):
                try:
                    subprocess.Popen(["cmd", "/c", "start", "", exe, f"--app={url}"], creationflags=0x08000000)
                    return
                except Exception:
                    pass
    webbrowser.open(url)


def already_running(cfg) -> bool:
    try:
        return requests.get(f"http://127.0.0.1:{cfg.port}/api/health", timeout=1.5).json().get("name") == "echo"
    except Exception:
        return False


def make_tray(echo, cfg, server_ref, url):
    try:
        import pystray
        from PIL import Image, ImageDraw
    except Exception:
        return None
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((6, 6, 58, 58), fill=(3, 10, 24, 255), outline=(0, 207, 255, 255), width=4)
    d.ellipse((14, 26, 24, 38), fill=(0, 207, 255, 255))
    d.arc((22, 14, 50, 50), -50, 50, fill=(0, 207, 255, 255), width=4)

    def toggle(icon, item):
        (echo.stop_mic if echo.mic and echo.mic.running else echo.start_mic)()

    def quit_(icon, item):
        icon.stop()
        if server_ref.get("server"):
            server_ref["server"].should_exit = True

    menu = pystray.Menu(
        pystray.MenuItem("Open Echo", lambda i, it: open_ui(url), default=True),
        pystray.MenuItem("Mic on", toggle, checked=lambda it: bool(echo.mic and echo.mic.running)),
        pystray.MenuItem("Quit", quit_))
    return pystray.Icon("echo", img, "Echo", menu)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--background", action="store_true", help="window mat kholo (login autostart)")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--type", action="store_true")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--no-mic", action="store_true")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--enroll", action="store_true")
    a = ap.parse_args()

    cfg = Config.load(dry=a.dry or os.getenv("ECHO_DRY") == "1")
    handlers = [RotatingFileHandler(cfg.data_dir / "echo.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")]
    if sys.stderr is not None:           # pythonw me stderr nahi hota
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s", handlers=handlers)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    log = logging.getLogger("echo")
    url = f"http://127.0.0.1:{cfg.port}"

    if not (a.type or a.enroll) and already_running(cfg):      # ek hi Echo chalega
        if a.show or not a.background:
            open_ui(url)
        return

    from echo_app.assistant import Echo

    if a.type or a.enroll:
        def pr(t, d):
            if t in ("reply", "notice", "log", "tool", "enroll", "show", "timing"):
                print(f"[{t}]", d.get("text") or d.get("prompt") or d.get("content") or d)
        echo = Echo(cfg, pr)
        if a.enroll:
            echo.start_mic()
            echo._enroll()
            return
        print("Echo ready (Ctrl+C = band). Likho:")
        try:
            while True:
                echo.handle_text(input("> "))
                time.sleep(0.3)
                while echo._busy:
                    time.sleep(0.2)
        except (KeyboardInterrupt, EOFError):
            echo.shutdown()
        return

    import uvicorn
    from echo_app.server import create_app
    app = create_app(cfg)
    echo = app.state.echo
    ref: dict = {}

    def boot():
        time.sleep(1.2)
        if cfg.auto_listen and not a.no_mic:
            try:
                echo.start_mic()
            except Exception as e:
                log.error("Mic start nahi hua: %s", e)
                echo.emit("notice", level="error", text=f"Mic start nahi hua: {e}")
        first_run = cfg.speaker_lock and not echo.gate.enrolled
        if a.show or first_run or (not a.background and not a.no_browser):
            open_ui(url)

    threading.Thread(target=boot, daemon=True).start()
    tray = make_tray(echo, cfg, ref, url)
    if tray:
        tray.run_detached()
    log.info("Echo chal raha hai: %s", url)
    if sys.stderr is not None:
        print(f"Echo chal raha hai: {url}   (tray icon se Quit)")
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=cfg.port, log_level="warning"))
    ref["server"] = server
    try:
        server.run()
    finally:
        echo.shutdown()
        if tray:
            tray.stop()


if __name__ == "__main__":
    main()
