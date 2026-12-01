"""
Auth database (SQLite) — users / groups / permissions / user_groups / group_permissions / alerts / audit_log

ใช้ sqlite3 ของ Python (ไม่ต้องติดตั้งเพิ่ม) + WAL mode + connection ต่อ thread
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .permissions import ADMIN_GROUP, DEFAULT_GROUPS, PERMISSIONS

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name          TEXT NOT NULL,
    password_hash TEXT,                       -- NULL = Google-only account
    google_sub    TEXT UNIQUE,
    avatar_url    TEXT,
    status        TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','pending','disabled')),
    created_at    REAL NOT NULL,
    last_login_at REAL,
    failed_logins INTEGER NOT NULL DEFAULT 0,
    locked_until  REAL
);
CREATE TABLE IF NOT EXISTS groups (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE COLLATE NOCASE,
    label       TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    is_system   INTEGER NOT NULL DEFAULT 0,
    created_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS permissions (
    code        TEXT PRIMARY KEY,
    label       TEXT NOT NULL,
    category    TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS user_groups (
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, group_id)
);
CREATE TABLE IF NOT EXISTS group_permissions (
    group_id        INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    permission_code TEXT NOT NULL REFERENCES permissions(code) ON DELETE CASCADE,
    PRIMARY KEY (group_id, permission_code)
);
CREATE TABLE IF NOT EXISTS alerts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    level      TEXT NOT NULL DEFAULT 'info' CHECK (level IN ('info','success','warning','error')),
    title      TEXT NOT NULL,
    message    TEXT NOT NULL DEFAULT '',
    link       TEXT,
    created_at REAL NOT NULL,
    read_at    REAL
);
CREATE INDEX IF NOT EXISTS ix_alerts_user ON alerts(user_id, read_at, id);
CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    at         REAL NOT NULL,
    actor_id   INTEGER,
    actor      TEXT,
    action     TEXT NOT NULL,
    target     TEXT,
    detail     TEXT
);
CREATE TABLE IF NOT EXISTS user_prefs (                  -- ค่า Settings ส่วนตัว (มีผลเฉพาะผู้ใช้คนนั้น)
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key        TEXT NOT NULL,
    value      TEXT NOT NULL,                             -- JSON
    updated_at REAL NOT NULL,
    PRIMARY KEY (user_id, key)
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self.write_lock = threading.RLock()
        with self.tx() as c:
            c.executescript(SCHEMA)
        self._seed()

    # ------------------------------------------------------------------ connection
    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "c", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=10, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA foreign_keys = ON")
            c.execute("PRAGMA journal_mode = WAL")
            self._local.c = c
        return c

    class _Tx:
        def __init__(self, db: "Database"):
            self.db = db

        def __enter__(self) -> sqlite3.Connection:
            self.db.write_lock.acquire()
            self.c = self.db.conn()
            return self.c

        def __exit__(self, et, ev, tb):
            try:
                if et is None:
                    self.c.commit()
                else:
                    self.c.rollback()
            finally:
                self.db.write_lock.release()
            return False

    def tx(self) -> "_Tx":
        return Database._Tx(self)

    def q(self, sql: str, args: Iterable[Any] = ()) -> List[sqlite3.Row]:
        return self.conn().execute(sql, tuple(args)).fetchall()

    def q1(self, sql: str, args: Iterable[Any] = ()) -> Optional[sqlite3.Row]:
        return self.conn().execute(sql, tuple(args)).fetchone()

    # ------------------------------------------------------------------ seed
    def _seed(self) -> None:
        now = time.time()
        with self.tx() as c:
            # permissions catalog always mirrors code
            c.executemany("INSERT INTO permissions(code,label,category,description) VALUES(?,?,?,?) "
                          "ON CONFLICT(code) DO UPDATE SET label=excluded.label, category=excluded.category, "
                          "description=excluded.description",
                          [(p.code, p.label, p.category, p.description) for p in PERMISSIONS])
            c.execute("DELETE FROM permissions WHERE code NOT IN (%s)" % ",".join("?" * len(PERMISSIONS)),
                      [p.code for p in PERMISSIONS])
            seeded = c.execute("SELECT value FROM meta WHERE key='groups_seeded'").fetchone()
            for g in DEFAULT_GROUPS:
                row = c.execute("SELECT id FROM groups WHERE name=?", (g["name"],)).fetchone()
                if row is None:
                    cur = c.execute("INSERT INTO groups(name,label,description,is_system,created_at) VALUES(?,?,?,?,?)",
                                    (g["name"], g["label"], g["description"], 1 if g["system"] else 0, now))
                    gid = cur.lastrowid
                    if not seeded or g["name"] == ADMIN_GROUP:
                        c.executemany("INSERT OR IGNORE INTO group_permissions VALUES(?,?)",
                                      [(gid, p) for p in g["permissions"]])
            # admin always has every permission (also new ones added in later versions)
            admin_id = c.execute("SELECT id FROM groups WHERE name=?", (ADMIN_GROUP,)).fetchone()["id"]
            c.executemany("INSERT OR IGNORE INTO group_permissions VALUES(?,?)",
                          [(admin_id, p.code) for p in PERMISSIONS])
            c.execute("INSERT OR REPLACE INTO meta VALUES('groups_seeded', '1')")
            c.execute("INSERT OR REPLACE INTO meta VALUES('schema_version', '1')")

    # ------------------------------------------------------------------ audit
    def audit(self, actor: Optional[Dict[str, Any]], action: str, target: str = "", detail: Any = None) -> None:
        with self.tx() as c:
            c.execute("INSERT INTO audit_log(at,actor_id,actor,action,target,detail) VALUES(?,?,?,?,?,?)",
                      (time.time(), (actor or {}).get("id"), (actor or {}).get("email") or "system", action, target,
                       json.dumps(detail, ensure_ascii=False) if detail is not None else None))
