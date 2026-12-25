"""SQLite memory: facts (pasand/jaankari), routines (shortcuts), aliases, history, tasks."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path


class Memory:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.executescript(
                """
                CREATE TABLE IF NOT EXISTS facts(key TEXT PRIMARY KEY, value TEXT NOT NULL, source TEXT, updated REAL);
                CREATE TABLE IF NOT EXISTS routines(name TEXT PRIMARY KEY, steps TEXT NOT NULL, updated REAL);
                CREATE TABLE IF NOT EXISTS aliases(name TEXT PRIMARY KEY, target TEXT NOT NULL, updated REAL);
                CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, role TEXT, text TEXT, channel TEXT);
                CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, goal TEXT, status TEXT, result TEXT, created REAL, finished REAL);
                """
            )
            self._db.commit()

    def _q(self, sql, args=()):
        with self._lock:
            cur = self._db.execute(sql, args)
            self._db.commit()
            return cur

    # ---- facts ----
    def remember(self, key: str, value: str, source: str = "user") -> None:
        key = " ".join(key.lower().split())[:80]
        self._q("INSERT INTO facts(key,value,source,updated) VALUES(?,?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, source=excluded.source, updated=excluded.updated",
                (key, value.strip()[:500], source, time.time()))

    def forget(self, key: str) -> bool:
        key = " ".join(key.lower().split())
        return self._q("DELETE FROM facts WHERE key=?", (key,)).rowcount > 0

    def facts(self) -> list[dict]:
        return [dict(r) for r in self._q("SELECT * FROM facts ORDER BY updated DESC").fetchall()]

    # ---- routines ----
    def save_routine(self, name: str, steps: list[str]) -> None:
        name = " ".join(name.lower().split())
        steps = [s.strip() for s in steps if s and s.strip()]
        if not name or not steps:
            raise ValueError("naam aur kam se kam ek step chahiye")
        self._q("INSERT INTO routines(name,steps,updated) VALUES(?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET steps=excluded.steps, updated=excluded.updated",
                (name, json.dumps(steps, ensure_ascii=False), time.time()))

    def get_routine(self, name: str) -> list[str] | None:
        name = " ".join(name.lower().split())
        r = self._q("SELECT steps FROM routines WHERE name=?", (name,)).fetchone()
        return json.loads(r["steps"]) if r else None

    def delete_routine(self, name: str) -> bool:
        return self._q("DELETE FROM routines WHERE name=?", (" ".join(name.lower().split()),)).rowcount > 0

    def routines(self) -> dict[str, list[str]]:
        return {r["name"]: json.loads(r["steps"]) for r in self._q("SELECT * FROM routines ORDER BY name").fetchall()}

    # ---- aliases (app/folder/file ke apne naam) ----
    def set_alias(self, name: str, target: str) -> None:
        self._q("INSERT INTO aliases(name,target,updated) VALUES(?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET target=excluded.target, updated=excluded.updated",
                (" ".join(name.lower().split()), target.strip(), time.time()))

    def alias(self, name: str) -> str | None:
        r = self._q("SELECT target FROM aliases WHERE name=?", (" ".join(name.lower().split()),)).fetchone()
        return r["target"] if r else None

    def delete_alias(self, name: str) -> bool:
        return self._q("DELETE FROM aliases WHERE name=?", (" ".join(name.lower().split()),)).rowcount > 0

    def aliases(self) -> dict[str, str]:
        return {r["name"]: r["target"] for r in self._q("SELECT * FROM aliases ORDER BY name").fetchall()}

    # ---- history ----
    def log(self, role: str, text: str, channel: str = "") -> None:
        self._q("INSERT INTO history(ts,role,text,channel) VALUES(?,?,?,?)", (time.time(), role, text, channel))

    def recent(self, n: int = 30) -> list[dict]:
        rows = self._q("SELECT * FROM history ORDER BY id DESC LIMIT ?", (n,)).fetchall()
        return [dict(r) for r in reversed(rows)]

    # ---- tasks ----
    def add_task(self, goal: str) -> int:
        return self._q("INSERT INTO tasks(goal,status,created) VALUES(?,?,?)", (goal, "running", time.time())).lastrowid

    def finish_task(self, tid: int, status: str, result: str) -> None:
        self._q("UPDATE tasks SET status=?, result=?, finished=? WHERE id=?", (status, result, time.time(), tid))

    def tasks(self, limit: int = 30) -> list[dict]:
        return [dict(r) for r in self._q("SELECT * FROM tasks ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]

    def task(self, tid: int) -> dict | None:
        r = self._q("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        return dict(r) if r else None

    def mark_stale_tasks(self) -> None:
        """Restart ke baad jo 'running' reh gaye unhe interrupted mark karo."""
        self._q("UPDATE tasks SET status='interrupted', finished=? WHERE status='running'", (time.time(),))

    # ---- prompt ke liye ----
    def context_block(self) -> str:
        lines = []
        facts = self.facts()[:40]
        if facts:
            lines.append("User ke baare me jo yaad hai:")
            lines += [f"- {f['key']}: {f['value']}" for f in facts]
        r = self.routines()
        if r:
            lines.append("Saved routines (naam -> steps): " + "; ".join(f"{k} -> {' | '.join(v)}" for k, v in list(r.items())[:20]))
        a = self.aliases()
        if a:
            lines.append("Saved aliases (naam -> target): " + "; ".join(f"{k} -> {v}" for k, v in list(a.items())[:30]))
        return "\n".join(lines)
