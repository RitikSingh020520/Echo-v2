"""Echo ke tools (laptop control + info). Har tool allowlisted hai; kharab/risky kaam ke liye confirmation zaroori."""
from __future__ import annotations

import html
import ipaddress
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import requests

log = logging.getLogger("echo.actions")
IS_WIN = sys.platform == "win32"
NO_WINDOW = 0x08000000 if IS_WIN else 0
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}

APPS = {
    "chrome": "chrome", "google chrome": "chrome", "edge": "msedge", "firefox": "firefox",
    "notepad": "notepad", "calculator": "calc", "calc": "calc", "paint": "mspaint",
    "vs code": "code", "vscode": "code", "visual studio code": "code", "explorer": "explorer",
    "file explorer": "explorer", "settings": "ms-settings:", "task manager": "taskmgr",
    "cmd": "cmd", "command prompt": "cmd", "terminal": "wt", "powershell": "powershell",
    "word": "winword", "excel": "excel", "powerpoint": "powerpnt", "spotify": "spotify:",
    "whatsapp": "whatsapp:", "camera": "microsoft.windows.camera:", "snipping tool": "snippingtool",
    "downloads": str(Path.home() / "Downloads"), "documents": str(Path.home() / "Documents"),
    "desktop": str(Path.home() / "Desktop"), "pictures": str(Path.home() / "Pictures"),
}
SAFE_SCHEMES = {"http", "https", "ms-settings", "whatsapp", "spotify", "mailto", "vscode", "microsoft.windows.camera"}
RISKY_EXT = {".exe", ".bat", ".cmd", ".ps1", ".msi", ".vbs", ".js", ".jar", ".scr", ".com", ".lnk", ".reg", ".hta", ".wsf"}
SKIP_DIRS = {"appdata", "node_modules", "__pycache__", "venv", ".venv", "site-packages", "$recycle.bin"}
TEXT_EXT = {".txt", ".md", ".py", ".js", ".ts", ".json", ".csv", ".html", ".css", ".log", ".ini", ".cfg", ".yaml", ".yml", ".xml", ".tex"}
DANGER_KEYS = {"alt+f4", "win+r", "ctrl+alt+delete", "ctrl+alt+del"}


# --------------------------------------------------------------------------- infra
@dataclass
class Ctx:
    echo: Any
    origin: str = "foreground"       # foreground | task:<id> | routine
    channel: str = "text"
    approved: bool = False
    should_stop: Callable[[], bool] = lambda: False

    @property
    def dry(self) -> bool:
        return self.echo.cfg.dry


@dataclass
class Tool:
    name: str
    desc: str
    props: dict
    required: list
    fn: Callable
    risk: Any = "safe"               # "safe" | "confirm" | callable(args, ctx)->str
    bg: bool = False                 # background task me use ho sakta hai
    info: bool = False               # result se jawab banta hai -> LLM ko result dikhana zaroori
    describe: Callable[[dict], str] | None = None

    def schema(self) -> dict:
        return {"name": self.name, "description": self.desc,
                "parameters": {"type": "object", "properties": self.props, "required": self.required}}


class Registry:
    def __init__(self):
        self.tools: dict[str, Tool] = {}

    def add(self, tool: Tool):
        self.tools[tool.name] = tool

    def schemas(self, background: bool = False) -> list[dict]:
        return [t.schema() for t in self.tools.values() if (t.bg or not background)]

    def is_info(self, name: str) -> bool:
        t = self.tools.get(name)
        return bool(t and t.info)

    def allowed(self, name: str, background: bool) -> bool:
        t = self.tools.get(name)
        return bool(t and (t.bg or not background))

    def risk_of(self, tool: Tool, args: dict, ctx: Ctx) -> str:
        return tool.risk(args, ctx) if callable(tool.risk) else tool.risk

    def call(self, name: str, args: dict, ctx: Ctx, background: bool = False) -> str:
        t = self.tools.get(name)
        if not t or not self.allowed(name, background):
            return f"Error: '{name}' tool is context me available nahi hai"
        try:
            if not ctx.approved and self.risk_of(t, args, ctx) == "confirm":
                summary = t.describe(args) if t.describe else f"{name} {json.dumps(args, ensure_ascii=False)[:200]}"
                pid = ctx.echo.pending.add(name, args, summary, ctx.origin)
                ctx.echo.on_pending(pid)
                return (f"CONFIRMATION_REQUIRED: user se pooch liya gaya hai ({summary}). Abhi ye kaam NAHI hua. "
                        "User ko ek chhote vaakya me 'pakka?' pooch ke ruk jao; iske baad is kaam ke liye kuch aur mat karo.")
            return str(t.fn(ctx, **args))
        except TypeError as e:
            return f"Error: arguments galat hain ({e})"
        except Exception as e:  # tool ka error model ko wapas
            log.exception("tool %s failed", name)
            return f"Error: {e}"


def _dry(ctx: Ctx, msg: str) -> str:
    return f"[dry-run] {msg}"


# --------------------------------------------------------------------------- scroll
class Scroller:
    def __init__(self, dry: bool = False):
        self.direction = 0   # 1 upar, -1 neeche, 0 ruka
        self.speed = 3
        self.dry = dry
        self._thread: threading.Thread | None = None

    @property
    def active(self) -> bool:
        return self.direction != 0

    def start(self, direction: str, speed: int | None = None):
        if speed:
            self.set_speed(speed)
        self.direction = 1 if direction == "up" else -1
        if not self.dry and not (self._thread and self._thread.is_alive()):
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def stop(self):
        self.direction = 0

    def set_speed(self, n: int):
        self.speed = max(1, min(10, int(n)))

    def _run(self):
        import pyautogui
        while True:
            if self.direction:
                try:
                    pyautogui.scroll(self.direction * self.speed * 20)
                except pyautogui.FailSafeException:  # mouse screen ke kone me = emergency stop
                    self.direction = 0
                except Exception:
                    self.direction = 0
            time.sleep(0.05)


def t_scroll(ctx: Ctx, direction: str, speed: int | None = None):
    sc = ctx.echo.scroller
    if direction == "stop":
        sc.stop()
        return "scroll ruk gaya"
    if direction not in ("up", "down"):
        return "Error: direction up/down/stop hona chahiye"
    sc.start(direction, speed)
    return f"scroll {direction}, speed {sc.speed}/10 (mouse jis window par hai wahi scroll hoga)"


def t_scroll_speed(ctx: Ctx, speed: int):
    ctx.echo.scroller.set_speed(speed)
    return f"scroll speed {ctx.echo.scroller.speed}/10"


# --------------------------------------------------------------------------- apps / urls
def _scheme(target: str) -> str | None:
    m = re.match(r"^([A-Za-z][\w.+\-]*):(?!\\|/(?!/))", target)
    return m.group(1).lower() if m and len(m.group(1)) > 1 else None


def _resolve_app(ctx: Ctx, name: str) -> str | None:
    key = " ".join(name.lower().split())
    return ctx.echo.mem.alias(key) or APPS.get(key)


def _launch(ctx: Ctx, target: str):
    sch = _scheme(target)
    if sch:
        if sch not in SAFE_SCHEMES:
            raise ValueError(f"'{sch}:' link allowed nahi hai")
        os.startfile(target)
    elif os.path.exists(target):
        if Path(target).suffix.lower() in RISKY_EXT and not ctx.approved:
            raise PermissionError("ye program/script hai, confirmation chahiye")
        os.startfile(target)
    elif re.fullmatch(r"[A-Za-z0-9_.\-]+", target):
        subprocess.Popen(["cmd", "/c", "start", "", target], creationflags=NO_WINDOW)
    else:
        raise ValueError("target valid nahi")


def _open_risk(args: dict, ctx: Ctx) -> str:
    t = _resolve_app(ctx, args.get("name", ""))
    if t and not _scheme(t) and os.path.exists(t) and Path(t).suffix.lower() in RISKY_EXT:
        return "confirm"
    return "safe"


_START_APPS: dict[str, str] = {}


def load_start_apps() -> int:
    """Windows ke installed apps (Store + normal) ki list. Background thread me, start par ek baar."""
    if not IS_WIN:
        return 0
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-StartApps | ConvertTo-Json -Compress"],
                           capture_output=True, text=True, timeout=25, creationflags=NO_WINDOW)
        data = json.loads(r.stdout or "[]")
        data = [data] if isinstance(data, dict) else data
        _START_APPS.update({d["Name"].lower(): d["AppID"] for d in data if d.get("Name") and d.get("AppID")})
    except Exception as e:
        log.warning("Get-StartApps fail: %s", e)
    return len(_START_APPS)


def match_start_app(name: str) -> tuple[str, str] | None:
    import difflib
    key = name.lower().strip()
    if key in _START_APPS:
        return key, _START_APPS[key]
    subs = [n for n in _START_APPS if key in n]
    if subs:
        n = min(subs, key=len)
        return n, _START_APPS[n]
    close = difflib.get_close_matches(key, list(_START_APPS), n=1, cutoff=0.62)
    return (close[0], _START_APPS[close[0]]) if close else None


def t_open_app(ctx: Ctx, name: str):
    t = _resolve_app(ctx, name)
    if ctx.dry:
        return _dry(ctx, f"open app '{name}' -> {t or 'installed apps list'}")
    if t:
        _launch(ctx, t)
        return f"'{name}' khol diya"
    if not _START_APPS:
        load_start_apps()
    m = match_start_app(name)
    if m:   # keyboard/Start menu ko chhue bina, seedha app khulti hai
        subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + m[1]], creationflags=NO_WINDOW)
        return f"'{m[0]}' khol diya"
    return f"'{name}' naam ki koi app nahi mili"


PROC = {"chrome": "chrome.exe", "edge": "msedge.exe", "firefox": "firefox.exe", "notepad": "notepad.exe",
        "calculator": "CalculatorApp.exe", "paint": "mspaint.exe", "vs code": "Code.exe", "spotify": "Spotify.exe",
        "word": "WINWORD.EXE", "excel": "EXCEL.EXE", "powerpoint": "POWERPNT.EXE", "whatsapp": "WhatsApp.exe",
        "task manager": "Taskmgr.exe"}


def t_close_app(ctx: Ctx, name: str):
    key = name.strip().lower()
    proc = PROC.get(key) or (key if re.fullmatch(r"[\w.\-]{1,40}", key) else None)
    if not proc:
        return "Error: process ka naam valid nahi"
    if not proc.lower().endswith(".exe"):
        proc += ".exe"
    if ctx.dry:
        return _dry(ctx, f"taskkill {proc}")
    r = subprocess.run(["taskkill", "/IM", proc], capture_output=True, text=True, creationflags=NO_WINDOW)
    return (r.stdout or r.stderr).strip()[:300] or "ho gaya"


def _check_url(url: str) -> str:
    p = urllib.parse.urlparse(url if "://" in url else "https://" + url)
    if p.scheme not in ("http", "https") or not p.netloc:
        raise ValueError("sirf http/https link allowed hai")
    return p.geturl()


def t_open_url(ctx: Ctx, url: str):
    url = _check_url(url)
    if ctx.dry:
        return _dry(ctx, f"browser me khola: {url}")
    import webbrowser
    webbrowser.open(url)
    return f"browser me khola: {url}"


# --------------------------------------------------------------------------- volume / media
def _set_volume(ctx: Ctx, pct: int) -> str:
    pct = max(0, min(100, int(pct)))
    if ctx.dry:
        return _dry(ctx, f"system volume {pct}%")
    try:
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
        dev = AudioUtilities.GetSpeakers()
        try:
            vol = dev.EndpointVolume                         # naya pycaw
        except AttributeError:                               # purana pycaw
            from comtypes import CLSCTX_ALL
            from ctypes import POINTER, cast
            iface = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            vol = cast(iface, POINTER(IAudioEndpointVolume))
        vol.SetMasterVolumeLevelScalar(pct / 100.0, None)
        vol.SetMute(0, None)
        return f"volume {pct}% kar diya"
    except Exception as e:
        log.warning("pycaw fail (%s); keyboard keys se kar raha hoon", e)
        import pyautogui
        pyautogui.press("volumedown", presses=50, interval=0.005)
        pyautogui.press("volumeup", presses=round(pct / 2), interval=0.005)
        return f"volume lagbhag {pct}% (keys se)"


def _get_volume() -> int | None:
    try:
        from pycaw.pycaw import AudioUtilities
        return round(AudioUtilities.GetSpeakers().EndpointVolume.GetMasterVolumeLevelScalar() * 100)
    except Exception:
        return None


def t_set_volume(ctx: Ctx, percent: int):
    return _set_volume(ctx, percent)


def t_change_volume(ctx: Ctx, delta: int):
    cur = _get_volume()
    if cur is None:
        if ctx.dry:
            return _dry(ctx, f"volume {delta:+d}")
        import pyautogui
        pyautogui.press("volumeup" if delta > 0 else "volumedown", presses=max(1, abs(delta) // 2), interval=0.01)
        return f"volume {delta:+d}% (keys se)"
    return _set_volume(ctx, cur + delta)


def t_media_key(ctx: Ctx, action: str):
    keys = {"play_pause": "playpause", "next": "nexttrack", "previous": "prevtrack", "mute": "volumemute"}
    if action not in keys:
        return "Error: action play_pause/next/previous/mute me se ho"
    if ctx.dry:
        return _dry(ctx, f"media key {action}")
    import pyautogui
    pyautogui.press(keys[action])
    return f"{action} ho gaya"


def yt_first_video(query: str) -> tuple[str, str | None]:
    """(url, title). yt-dlp ho to wo, nahi to search page se; warna search URL."""
    try:
        import yt_dlp
        with yt_dlp.YoutubeDL({"quiet": True, "extract_flat": True, "skip_download": True, "no_warnings": True}) as y:
            e = y.extract_info(f"ytsearch1:{query}", download=False)["entries"][0]
            return f"https://www.youtube.com/watch?v={e['id']}", e.get("title")
    except Exception:
        pass
    try:
        r = requests.get("https://www.youtube.com/results", params={"search_query": query, "hl": "en"}, headers=UA, timeout=10)
        m = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})"', r.text)
        if m:
            t = re.search(r'"videoRenderer":\{"videoId":"%s".*?"title":\{"runs":\[\{"text":"(.*?)"\}' % m.group(1), r.text, re.S)
            title = json.loads('"' + t.group(1) + '"') if t else None
            return f"https://www.youtube.com/watch?v={m.group(1)}", title
    except Exception as e:
        log.warning("youtube scrape fail: %s", e)
    return "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query), None


# ---- Windows: browser window ko bina focus churaye minimized chalana ----
def _browser_exe() -> str | None:
    for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(var)
        if not base:
            continue
        for rel in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
            p = Path(base) / rel
            if p.exists():
                return str(p)
    return shutil.which("chrome") or shutil.which("msedge")


class _Win:
    """ctypes se window control. Sirf Windows par."""
    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.u = ctypes.windll.user32
        self.ct, self.wt = ctypes, wintypes

    def foreground(self) -> int:
        return self.u.GetForegroundWindow()

    def top_windows(self) -> dict[int, str]:
        out: dict[int, str] = {}
        cb_t = self.ct.WINFUNCTYPE(self.wt.BOOL, self.wt.HWND, self.wt.LPARAM)

        def cb(h, _):
            if self.u.IsWindowVisible(h):
                n = self.u.GetWindowTextLengthW(h)
                buf = self.ct.create_unicode_buffer(n + 1)
                self.u.GetWindowTextW(h, buf, n + 1)
                if buf.value:
                    out[int(h)] = buf.value
            return True
        self.u.EnumWindows(cb_t(cb), 0)
        return out

    def minimize(self, h: int):
        self.u.ShowWindow(h, 7)            # SW_SHOWMINNOACTIVE: minimize, focus nahi lete

    def show(self, h: int):
        self.u.ShowWindow(h, 9)            # SW_RESTORE
        self.u.SetForegroundWindow(h)

    def refocus(self, h: int):
        if h:
            self.u.keybd_event(0x12, 0, 0, 0)          # Alt trick: Windows focus-lock todta hai
            self.u.SetForegroundWindow(h)
            self.u.keybd_event(0x12, 0, 2, 0)


def _open_background(ctx: Ctx, url: str) -> str:
    exe = _browser_exe()
    if not IS_WIN or not exe:
        import webbrowser
        webbrowser.open(url)
        return "normal browser me khola (background window ke liye Chrome/Edge chahiye)"
    w = _Win()
    prev, before = w.foreground(), set(w.top_windows())
    prof = ctx.echo.cfg.data_dir / "yt-profile"
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 7
    subprocess.Popen([exe, f"--user-data-dir={prof}", "--autoplay-policy=no-user-gesture-required", "--new-window",
                      "--no-first-run", "--no-default-browser-check", url], startupinfo=si)
    deadline = time.time() + 8
    while time.time() < deadline:
        time.sleep(0.2)
        new = {h: t for h, t in w.top_windows().items() if h not in before}
        if new:
            h = next((h for h, t in new.items() if "youtube" in t.lower()), next(iter(new)))
            ctx.echo.media_hwnd = h
            w.minimize(h)
            w.refocus(prev)
            return "background me (minimized window)"
    w.refocus(prev)
    return "background me"


def t_play_youtube(ctx: Ctx, query: str, volume: int | None = None):
    out = []
    if volume is not None:
        out.append(_set_volume(ctx, volume))
    url, title = yt_first_video(query)
    if ctx.dry:
        return _dry(ctx, f"YouTube ({ctx.echo.cfg.yt_mode}): {title or query} -> {url}; " + " ".join(out))
    if ctx.echo.cfg.yt_mode == "front":
        import webbrowser
        webbrowser.open(url)
        where = "saamne"
    else:
        where = _open_background(ctx, url)
    kind = f"'{title}' chala diya" if "watch?v=" in url else "search page khola (seedha video nahi mila)"
    return f"YouTube par {kind} ({where}). " + " ".join(out)


def t_media_window(ctx: Ctx, action: str):
    h = getattr(ctx.echo, "media_hwnd", 0)
    if ctx.dry:
        return _dry(ctx, f"media window {action}")
    if not IS_WIN or not h:
        return "Echo ki koi media window khuli nahi hai"
    w = _Win()
    if action == "show":
        w.show(h)
        return "video window saamne le aaya"
    w.minimize(h)
    return "video window chhupa di (awaaz chalti rahegi)"


# --------------------------------------------------------------------------- keyboard
def t_type_text(ctx: Ctx, text: str):
    if ctx.dry:
        return _dry(ctx, f"type: {text[:60]}")
    import pyautogui
    if text.isascii():
        pyautogui.write(text, interval=0.01)
    else:  # Hindi/unicode -> clipboard paste
        import tkinter
        root = tkinter.Tk()
        root.withdraw()
        root.clipboard_clear()
        root.clipboard_append(text)
        root.update()
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.3)
        root.destroy()
    return f"{len(text)} characters type kiye (jo window focus me hai wahan)"


def _keys_risk(args: dict, ctx: Ctx) -> str:
    return "confirm" if args.get("keys", "").lower().replace(" ", "") in DANGER_KEYS else "safe"


def t_press_keys(ctx: Ctx, keys: str):
    parts = [k.strip().lower() for k in keys.split("+") if k.strip()]
    if not parts or len(parts) > 4:
        return "Error: keys jaise 'ctrl+c' ya 'enter'"
    if ctx.dry:
        return _dry(ctx, f"keys {'+'.join(parts)}")
    import pyautogui
    pyautogui.hotkey(*parts)
    return f"{'+'.join(parts)} dabaya"


def t_screenshot(ctx: Ctx):
    folder = Path.home() / "Pictures" / "Echo"
    path = folder / time.strftime("screenshot_%Y%m%d_%H%M%S.png")
    if ctx.dry:
        return _dry(ctx, f"screenshot -> {path}")
    import pyautogui
    folder.mkdir(parents=True, exist_ok=True)
    pyautogui.screenshot(str(path))
    return f"screenshot save hua: {path}"


# --------------------------------------------------------------------------- files
def _priority_roots() -> list[Path]:
    h = Path.home()
    names = ["Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music"]
    roots = [h / n for n in names if (h / n).exists()]
    for extra in h.glob("OneDrive*"):
        roots += [extra / n for n in names if (extra / n).exists()]
    return roots + [h]


def find_in(roots: list[Path], tokens: list[str], exts: set[str] | None = None, limit: int = 8, budget: float = 6.0,
            stop_at: int = 25) -> list[str]:
    """Priority folders pehle; kaafi hits milte hi ruk jao (poora disk nahi ghoomta)."""
    seen, found, start = set(), [], time.time()
    for root in roots:
        for dp, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith(".")]
            if dp in seen:
                continue
            seen.add(dp)
            for f in files:
                fl = f.lower()
                if all(t in fl for t in tokens) and (not exts or Path(f).suffix.lower() in exts):
                    found.append(os.path.join(dp, f))
            if len(found) >= stop_at or time.time() - start > budget:
                break
        if len(found) >= stop_at or (found and time.time() - start > 1.5) or time.time() - start > budget:
            break

    def mt(p):
        try:
            return os.path.getmtime(p)
        except OSError:
            return 0
    return sorted(set(found), key=mt, reverse=True)[:limit]


def t_find_files(ctx: Ctx, query: str, extension: str | None = None, folder: str | None = None):
    tokens = [w for w in query.lower().split() if w not in {"file", "files", "meri", "mera", "wali", "wala", "ki", "ka", "ko"}]
    if not tokens and not extension:
        return "Error: kya dhundhna hai?"
    exts = {("." + extension.lower().lstrip("."))} if extension else None
    roots = [Path(folder).expanduser()] if folder else _priority_roots()
    res = find_in(roots, tokens, exts)
    ctx.echo.last_results = res
    if not res:
        return "Koi file nahi mili"
    return "Mili files (number se kholo):\n" + "\n".join(f"{i}. {p}" for i, p in enumerate(res, 1))


def t_search_in_files(ctx: Ctx, text: str, folder: str | None = None):
    needle = text.lower()
    roots = [Path(folder).expanduser()] if folder else _priority_roots()[:-1]
    hits, start = [], time.time()
    for root in roots:
        for dp, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith(".")]
            for f in files:
                p = os.path.join(dp, f)
                if Path(f).suffix.lower() in TEXT_EXT:
                    try:
                        if os.path.getsize(p) < 2_000_000 and needle in Path(p).read_text(encoding="utf-8", errors="ignore").lower():
                            hits.append(p)
                    except OSError:
                        pass
                if len(hits) >= 8 or time.time() - start > 20:
                    break
            if len(hits) >= 8 or time.time() - start > 20:
                break
    ctx.echo.last_results = hits
    return ("Text in files me mila:\n" + "\n".join(f"{i}. {p}" for i, p in enumerate(hits, 1))) if hits else "Is text wali koi (text-type) file nahi mili"


def _pick_path(ctx: Ctx, number: int | None, path: str | None) -> str:
    if number is not None:
        res = ctx.echo.last_results
        if not 1 <= number <= len(res):
            raise ValueError("is number ki file nahi hai; pehle find_files chalao")
        return res[number - 1]
    if path:
        return str(Path(path).expanduser())
    raise ValueError("number ya path do")


def _open_file_risk(args: dict, ctx: Ctx) -> str:
    try:
        p = _pick_path(ctx, args.get("number"), args.get("path"))
    except ValueError:
        return "safe"
    return "confirm" if Path(p).suffix.lower() in RISKY_EXT else "safe"


def t_open_file(ctx: Ctx, number: int | None = None, path: str | None = None, reveal: bool = False):
    p = _pick_path(ctx, number, path)
    if not os.path.exists(p):
        return "Error: file exist nahi karti"
    if ctx.dry:
        return _dry(ctx, f"{'folder me dikhaya' if reveal else 'khola'}: {p}")
    if reveal:
        subprocess.Popen(["explorer", f"/select,{p}"])
        return f"folder me dikha diya: {p}"
    os.startfile(p)
    return f"khola: {p}"


def _protected(p: Path) -> bool:
    p = p.resolve()
    guarded = [Path.home(), Path(p.anchor)] + [Path(os.environ.get(k, "?")) for k in ("WINDIR", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA")]
    return any(p == g.resolve() for g in guarded if str(g) != "?") or len(p.parts) <= 2


def t_delete_file(ctx: Ctx, path: str):
    p = Path(path).expanduser()
    if not p.exists():
        return "Error: file nahi mili"
    if _protected(p):
        return "Error: ye jagah protected hai"
    if ctx.dry:
        return _dry(ctx, f"recycle bin me bheja: {p}")
    from send2trash import send2trash
    send2trash(str(p))
    return f"Recycle Bin me bhej diya: {p}"


def t_move_file(ctx: Ctx, source: str, destination: str):
    s, d = Path(source).expanduser(), Path(destination).expanduser()
    if not s.exists():
        return "Error: source nahi mila"
    if _protected(s):
        return "Error: source protected hai"
    if d.is_dir():
        d = d / s.name
    if d.exists():
        return "Error: destination pe pehle se kuch hai (overwrite nahi karunga)"
    if ctx.dry:
        return _dry(ctx, f"move {s} -> {d}")
    d.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(s), str(d))
    return f"moved: {d}"


def t_save_text_file(ctx: Ctx, filename: str, content: str):
    name = re.sub(r"[^\w .\-]", "_", filename).strip() or "note.txt"
    if "." not in name:
        name += ".txt"
    folder = Path.home() / "Documents" / "Echo"
    if ctx.dry:
        return _dry(ctx, f"save {folder / name} ({len(content)} chars)")
    folder.mkdir(parents=True, exist_ok=True)
    p, n = folder / name, 1
    while p.exists():
        p = folder / f"{Path(name).stem}_{n}{Path(name).suffix}"
        n += 1
    p.write_text(content, encoding="utf-8")
    return f"save kiya: {p}"


# --------------------------------------------------------------------------- web
def _public_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    return all(ipaddress.ip_address(i[4][0]).is_global for i in infos)


def _strip_html(s: str) -> str:
    s = re.sub(r"(?is)<(script|style|noscript|svg).*?</\1>", " ", s)
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    return " ".join(html.unescape(s).split())


def parse_ddg(page: str, limit: int = 5) -> list[tuple[str, str, str]]:
    out = []
    for m in re.finditer(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>(.*?)(?=<a[^>]+class="result__a"|$)', page, re.S):
        href, title, tail = m.group(1), _strip_html(m.group(2)), m.group(3)
        if "uddg=" in href:
            href = urllib.parse.unquote(href.split("uddg=")[1].split("&")[0])
        elif href.startswith("//"):
            href = "https:" + href
        sn = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', tail, re.S)
        out.append((title, href, _strip_html(sn.group(1)) if sn else ""))
        if len(out) >= limit:
            break
    return out


def t_web_search(ctx: Ctx, query: str):
    r = requests.post("https://html.duckduckgo.com/html/", data={"q": query}, headers=UA, timeout=12)
    res = parse_ddg(r.text)
    if not res:
        return "Search se kuch nahi mila (ya search page ka format badla hai)"
    return "\n".join(f"{i}. {t}\n   {u}\n   {s}" for i, (t, u, s) in enumerate(res, 1))


def t_fetch_url(ctx: Ctx, url: str):
    url = _check_url(url)
    host = urllib.parse.urlparse(url).hostname or ""
    if not _public_host(host):
        return "Error: sirf public internet ke links allowed hain"
    r = requests.get(url, headers=UA, timeout=15, allow_redirects=False)
    hops = 0
    while r.is_redirect and hops < 4:   # har redirect ko dobara public check
        nxt = urllib.parse.urljoin(url, r.headers.get("Location", ""))
        if not _public_host(urllib.parse.urlparse(_check_url(nxt)).hostname or ""):
            return "Error: redirect private address par ja raha tha"
        url, hops = nxt, hops + 1
        r = requests.get(url, headers=UA, timeout=15, allow_redirects=False)
    text = _strip_html(r.text) if "html" in r.headers.get("content-type", "") else r.text
    return f"[{r.status_code}] {url}\n{text[:6000]}"


def t_ask_other_ai(ctx: Ctx, provider: str, question: str):
    cfg = ctx.echo.cfg
    if provider == "chatgpt" and cfg.openai_ready:
        r = requests.post("https://api.openai.com/v1/chat/completions",
                          headers={"Authorization": f"Bearer {cfg.openai_key}"}, timeout=90,
                          json={"model": cfg.openai_model, "messages": [{"role": "user", "content": question}]})
        if r.status_code != 200:
            return f"Error: ChatGPT {r.status_code}"
        return r.json()["choices"][0]["message"]["content"]
    if provider == "claude" and cfg.anthropic_ready:
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=90,
                          headers={"x-api-key": cfg.anthropic_key, "anthropic-version": "2023-06-01"},
                          json={"model": cfg.anthropic_model, "max_tokens": 1500, "messages": [{"role": "user", "content": question}]})
        if r.status_code != 200:
            return f"Error: Claude {r.status_code}"
        return "".join(b.get("text", "") for b in r.json().get("content", []))
    return f"Error: {provider} configured nahi hai (.env me key aur model daalo)"


# --------------------------------------------------------------------------- system
def system_snapshot() -> dict:
    import psutil
    out: dict = {"cpu": psutil.cpu_percent(interval=None), "ram": psutil.virtual_memory().percent}
    try:
        out["disk"] = psutil.disk_usage(str(Path.home().anchor or "/")).percent
    except Exception:
        out["disk"] = None
    b = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    out["battery"] = {"percent": round(b.percent), "plugged": b.power_plugged} if b else None
    return out


def t_system_info(ctx: Ctx):
    import psutil
    psutil.cpu_percent(interval=0.3)
    s = system_snapshot()
    s["cpu"] = psutil.cpu_percent(interval=None)
    b = s["battery"]
    return (f"CPU {s['cpu']}%, RAM {s['ram']}%, Disk {s['disk']}%"
            + (f", Battery {b['percent']}% ({'charging' if b['plugged'] else 'on battery'})" if b else ", battery info nahi"))


def t_lock(ctx: Ctx):
    if ctx.dry:
        return _dry(ctx, "lock screen")
    subprocess.Popen(["rundll32.exe", "user32.dll,LockWorkStation"])
    return "screen lock ho gayi"


def t_power(ctx: Ctx, action: str):
    cmds = {"shutdown": ["shutdown", "/s", "/t", "30"], "restart": ["shutdown", "/r", "/t", "30"],
            "logoff": ["shutdown", "/l"], "sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
            "cancel": ["shutdown", "/a"]}
    if action not in cmds:
        return "Error: action shutdown/restart/logoff/sleep/cancel"
    if ctx.dry:
        return _dry(ctx, f"power {action}")
    subprocess.Popen(cmds[action], creationflags=NO_WINDOW)
    return f"{action} shuru" + (" (30 second me; rokne ke liye 'shutdown cancel' bolo)" if action in ("shutdown", "restart") else "")


def t_run_powershell(ctx: Ctx, command: str):
    if ctx.dry:
        return _dry(ctx, f"powershell: {command}")
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
                       capture_output=True, text=True, timeout=60, creationflags=NO_WINDOW)
    return ((r.stdout or "") + (r.stderr or "")).strip()[:3000] or f"(exit {r.returncode})"


# --------------------------------------------------------------------------- memory / output / tasks
def t_remember(ctx: Ctx, key: str, value: str):
    ctx.echo.mem.remember(key, value, source="user")
    ctx.echo.emit("memory")
    return f"yaad rakh liya: {key} = {value}"


def t_forget(ctx: Ctx, key: str):
    ok = ctx.echo.mem.forget(key)
    ctx.echo.emit("memory")
    return "bhool gaya" if ok else "aisi koi yaad nahi mili"


def t_save_routine(ctx: Ctx, name: str, steps: list):
    ctx.echo.mem.save_routine(name, [str(s) for s in steps])
    ctx.echo.emit("memory")
    return f"routine '{name}' save: {len(steps)} steps. Ab bas '{name}' bolo."


def t_delete_routine(ctx: Ctx, name: str):
    ok = ctx.echo.mem.delete_routine(name)
    ctx.echo.emit("memory")
    return "hata diya" if ok else "aisi routine nahi mili"


def t_run_routine(ctx: Ctx, name: str):
    return ctx.echo.run_routine(name, ctx)


def t_save_alias(ctx: Ctx, name: str, target: str):
    target = target.strip()
    sch = _scheme(target)
    if sch and sch not in SAFE_SCHEMES:
        return f"Error: '{sch}:' target allowed nahi"
    if not sch and not os.path.exists(target) and not re.fullmatch(r"[A-Za-z0-9_.\-]+", target):
        return "Error: target ek existing path, http link ya program ka naam hona chahiye"
    ctx.echo.mem.set_alias(name, target)
    ctx.echo.emit("memory")
    return f"'{name}' ab '{target}' ko khologa"


def t_show_text(ctx: Ctx, title: str, content: str):
    ctx.echo.emit("show", title=title, content=content, origin=ctx.origin)
    return "screen par dikha diya"


def t_speak_aloud(ctx: Ctx, text: str):
    ctx.echo.say(text)
    return "bol diya"


def t_start_task(ctx: Ctx, goal: str):
    tid = ctx.echo.tasks.start(goal)
    return f"background task #{tid} shuru ho gaya; khatam hone par batata hoon"


def t_list_tasks(ctx: Ctx):
    rows = ctx.echo.mem.tasks(8)
    return "\n".join(f"#{r['id']} [{r['status']}] {r['goal'][:80]}" + (f" -> {str(r['result'])[:120]}" if r["result"] else "") for r in rows) or "koi task nahi"


def t_cancel_task(ctx: Ctx, task_id: int):
    return "cancel bhej diya" if ctx.echo.tasks.cancel(int(task_id)) else "ye task chal nahi raha"


# --------------------------------------------------------------------------- registry
def S(t="string", d="", **kw):
    return {"type": t, "description": d, **kw}


def build_registry(cfg) -> Registry:
    R = Registry()
    add = lambda *a, **k: R.add(Tool(*a, **k))

    add("scroll", "Mouse ke neeche wali window ko lagatar scroll karo (jab tak stop na bola jaye). speed 1-10.",
        {"direction": S(d="up, down ya stop", enum=["up", "down", "stop"]), "speed": S("integer", "1-10", minimum=1, maximum=10)},
        ["direction"], t_scroll)
    add("scroll_speed", "Chalte hue scroll ki speed badlo (1-10).", {"speed": S("integer", "1-10")}, ["speed"], t_scroll_speed)
    add("open_app", "App ya folder kholo (chrome, notepad, vs code, spotify, downloads...). Naam user ke saved aliases se bhi match hota hai.",
        {"name": S(d="app ka naam")}, ["name"], t_open_app, risk=_open_risk, describe=lambda a: f"program chalana: {a.get('name')}")
    add("close_app", "Chalti hui app band karo (normal close request).", {"name": S(d="app ka naam")}, ["name"], t_close_app,
        risk="confirm", describe=lambda a: f"app band karna: {a.get('name')}")
    add("media_window", "Echo ne jo YouTube/video window background me chalayi hai use saamne lao (show) ya chhupao (hide).",
        {"action": S(enum=["show", "hide"])}, ["action"], t_media_window)
    add("open_url", "Browser me website kholo.", {"url": S(d="http/https link ya domain")}, ["url"], t_open_url)
    add("play_youtube", "YouTube par query ka pehla video khol ke chalao; optional system volume percent set karo.",
        {"query": S(d="kya chalana hai, jaise 'snax gaming'"), "volume": S("integer", "0-100, optional")}, ["query"], t_play_youtube)
    add("set_volume", "System volume percent set karo (0-100).", {"percent": S("integer", "0-100")}, ["percent"], t_set_volume)
    add("change_volume", "System volume thoda badhao/ghatao (delta +/- percent).", {"delta": S("integer", "jaise 10 ya -10")}, ["delta"], t_change_volume)
    add("media_key", "Media control: play_pause, next, previous, mute.", {"action": S(enum=["play_pause", "next", "previous", "mute"])}, ["action"], t_media_key)
    add("type_text", "Jo window focus me hai usme text type karo (Hindi bhi).", {"text": S()}, ["text"], t_type_text)
    add("press_keys", "Keyboard shortcut dabao, jaise 'ctrl+c', 'enter', 'alt+tab', 'win+d'.", {"keys": S()}, ["keys"], t_press_keys,
        risk=_keys_risk, describe=lambda a: f"keys dabana: {a.get('keys')}")
    add("screenshot", "Poori screen ka screenshot Pictures/Echo me save karo.", {}, [], t_screenshot)
    add("find_files", "Laptop me file naam se dhundo (Desktop/Documents/Downloads pehle). Sabse nayi pehle.",
        {"query": S(d="naam ke shabd"), "extension": S(d="optional, jaise pdf"), "folder": S(d="optional folder path")}, ["query"], t_find_files, bg=True)
    add("search_in_files", "Text files ke andar ka content dhundo (txt, md, py, csv, json...).",
        {"text": S(), "folder": S(d="optional")}, ["text"], t_search_in_files, bg=True)
    add("open_file", "find_files ke result ka number ya path do; file kholo ya folder me dikhao.",
        {"number": S("integer", "find_files list ka number"), "path": S(), "reveal": S("boolean", "True = folder me highlight")}, [],
        t_open_file, risk=_open_file_risk, describe=lambda a: f"program/script chalana: {a.get('path') or ('result #' + str(a.get('number')))}")
    add("delete_file", "File/folder ko Recycle Bin me bhejo.", {"path": S()}, ["path"], t_delete_file, risk="confirm", bg=True,
        describe=lambda a: f"Recycle Bin me bhejna: {a.get('path')}")
    add("move_file", "File/folder move ya rename karo (overwrite nahi karta).", {"source": S(), "destination": S()}, ["source", "destination"],
        t_move_file, risk="confirm", bg=True, describe=lambda a: f"move: {a.get('source')} -> {a.get('destination')}")
    add("save_text_file", "Text ko Documents/Echo me file ki tarah save karo.", {"filename": S(), "content": S()}, ["filename", "content"], t_save_text_file, bg=True)
    add("web_search", "Internet par taaza jaankari search karo (title, link, snippet).", {"query": S()}, ["query"], t_web_search, bg=True)
    add("fetch_url", "Ek public web page ka text padho.", {"url": S()}, ["url"], t_fetch_url, bg=True)
    if cfg.openai_ready or cfg.anthropic_ready:
        add("ask_other_ai", "Mushkil sawal ke liye dusre AI (chatgpt ya claude) se poochho.",
            {"provider": S(enum=["chatgpt", "claude"]), "question": S()}, ["provider", "question"], t_ask_other_ai, bg=True)
    add("system_info", "CPU, RAM, disk, battery.", {}, [], t_system_info, bg=True)
    add("lock_screen", "Laptop screen lock karo.", {}, [], t_lock)
    add("power", "shutdown/restart/logoff/sleep (30s delay), ya cancel.", {"action": S(enum=["shutdown", "restart", "logoff", "sleep", "cancel"])},
        ["action"], t_power, risk=lambda a, c: "safe" if a.get("action") == "cancel" else "confirm", describe=lambda a: f"laptop ko {a.get('action')} karna")
    if cfg.allow_shell:
        add("run_powershell", "PowerShell command chalao (har baar user ki confirmation ke baad).", {"command": S()}, ["command"], t_run_powershell,
            risk="confirm", describe=lambda a: f"PowerShell command: {a.get('command')}")
    add("remember_fact", "User ki pasand/naam/jaankari hamesha ke liye yaad rakho.", {"key": S(d="chhota label"), "value": S()}, ["key", "value"], t_remember, bg=True)
    add("forget_fact", "Koi yaad bhula do.", {"key": S()}, ["key"], t_forget)
    add("save_routine", "Naya shortcut/routine save karo: ek naam aur commands ki list (user ki bhasha me).",
        {"name": S(d="jaise 'kaam shuru'"), "steps": {"type": "array", "items": {"type": "string"}, "description": "commands, jaise ['chrome kholo','vs code kholo']"}},
        ["name", "steps"], t_save_routine)
    add("delete_routine", "Saved routine hatao.", {"name": S()}, ["name"], t_delete_routine)
    add("run_routine", "Saved routine chalao.", {"name": S()}, ["name"], t_run_routine)
    add("save_alias", "App/folder/file/link ko user ke apne naam se save karo (target: existing path, http link ya program ka naam).",
        {"name": S(), "target": S()}, ["name", "target"], t_save_alias)
    add("show_text", "Lamba/likha hua jawab screen par dikhao (jab user 'likh kar do' bole).", {"title": S(), "content": S()}, ["title", "content"], t_show_text, bg=True)
    add("speak_aloud", "Text ko awaaz me bolo (jab user text se likhe par 'bolkar batao' kahe).", {"text": S()}, ["text"], t_speak_aloud)
    add("start_background_task", "Lamba kaam (research, files ka kaam, summary) background me shuru karo jab tak user doosra kaam kare.",
        {"goal": S(d="poora kaam, saaf shabdon me")}, ["goal"], t_start_task)
    add("list_tasks", "Background tasks ki haalat.", {}, [], t_list_tasks)
    add("cancel_task", "Chalta hua background task roko.", {"task_id": S("integer")}, ["task_id"], t_cancel_task)
    for n in ("find_files", "search_in_files", "web_search", "fetch_url", "ask_other_ai", "system_info", "list_tasks", "run_powershell"):
        if n in R.tools:
            R.tools[n].info = True
    return R
