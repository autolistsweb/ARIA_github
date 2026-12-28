"""
ARIA Store
==========
SQLite-backed catalogue for chats and projects. Replaces the slow
"scan every JSON file" approach with indexed queries + full-text search,
and gives every session a real ID so chats can be resumed exactly.

ChromaDB stays as ARIA's semantic memory; this store handles the structured
records (sessions, turns, projects) and keyword search/cataloguing.

Public API (all thread-safe):
    store = ChatStore(db_path)
    store.save_session(session_id, project, conversation, started_at, model, title)
    store.add_turn(session_id, role, content)              # live append
    store.get_session(session_id) -> dict (with 'conversation')
    store.list_sessions(project=None, favourite=None, limit, offset) -> [meta]
    store.search(query, limit) -> [meta + 'snippet']
    store.set_favourite(session_id, bool) / store.set_title(session_id, str)
    store.add_tag / remove_tag / get_tags / list_tags
    store.delete_session(session_id)
    store.migrate_json_dir(sessions_dir) -> count
    store.stats() -> dict
"""

import os
import json
import sqlite3
import threading
import datetime


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _title_from(conversation):
    for t in conversation or []:
        if t.get("role") == "user" and t.get("content", "").strip():
            s = t["content"].strip().replace("\n", " ")
            return (s[:60] + "…") if len(s) > 60 else s
    return "(empty session)"


class ChatStore:
    def __init__(self, db_path):
        self.db_path = db_path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self.fts = True
        self._create_schema()

    # ── schema ────────────────────────────────────────────────────────────
    def _create_schema(self):
        c = self._conn
        c.executescript("""
        CREATE TABLE IF NOT EXISTS sessions (
            id         TEXT PRIMARY KEY,
            project    TEXT DEFAULT 'General',
            title      TEXT,
            started_at TEXT,
            updated_at TEXT,
            model      TEXT,
            favourite  INTEGER DEFAULT 0,
            summary    TEXT
        );
        CREATE TABLE IF NOT EXISTS turns (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT,
            idx        INTEGER,
            role       TEXT,
            content    TEXT,
            ts         TEXT
        );
        CREATE TABLE IF NOT EXISTS tags (
            session_id TEXT,
            tag        TEXT,
            UNIQUE(session_id, tag)
        );
        CREATE INDEX IF NOT EXISTS idx_turns_session  ON turns(session_id);
        CREATE INDEX IF NOT EXISTS idx_sessions_upd    ON sessions(updated_at DESC);
        CREATE INDEX IF NOT EXISTS idx_sessions_proj   ON sessions(project);
        """)
        try:
            c.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS search_fts
                         USING fts5(session_id UNINDEXED, content);""")
        except sqlite3.OperationalError:
            self.fts = False  # FTS5 not compiled in — fall back to LIKE
        c.commit()

    # ── writes ──────────────────────────────────────────────────────────────
    def ensure_session(self, session_id, project="General", started_at=None, model=None):
        with self._lock:
            row = self._conn.execute("SELECT id FROM sessions WHERE id=?", (session_id,)).fetchone()
            if not row:
                self._conn.execute(
                    "INSERT INTO sessions(id,project,title,started_at,updated_at,model) "
                    "VALUES(?,?,?,?,?,?)",
                    (session_id, project, "(new session)", started_at or _now(), _now(), model))
                self._conn.commit()

    def add_turn(self, session_id, role, content, project="General", model=None):
        if not content:
            return
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO sessions(id,project,title,started_at,updated_at,model) "
                "VALUES(?,?,?,?,?,?)",
                (session_id, project, None, _now(), _now(), model))
            n = self._conn.execute(
                "SELECT COALESCE(MAX(idx),-1)+1 FROM turns WHERE session_id=?",
                (session_id,)).fetchone()[0]
            self._conn.execute(
                "INSERT INTO turns(session_id,idx,role,content,ts) VALUES(?,?,?,?,?)",
                (session_id, n, role, content, _now()))
            # set a title from the first user turn if not yet set
            cur = self._conn.execute("SELECT title FROM sessions WHERE id=?", (session_id,)).fetchone()
            if cur and (not cur["title"] or cur["title"] in ("(new session)", None)) and role == "user":
                t = content.strip().replace("\n", " ")
                t = (t[:60] + "…") if len(t) > 60 else t
                self._conn.execute("UPDATE sessions SET title=? WHERE id=?", (t, session_id))
            self._conn.execute("UPDATE sessions SET updated_at=? WHERE id=?", (_now(), session_id))
            if self.fts:
                self._conn.execute("INSERT INTO search_fts(session_id,content) VALUES(?,?)",
                                   (session_id, content))
            self._conn.commit()

    def save_session(self, session_id, project, conversation, started_at=None,
                     model=None, title=None, summary=None):
        """Full replace of a session's turns (used on close and for migration)."""
        with self._lock:
            title = title or _title_from(conversation)
            self._conn.execute(
                "INSERT INTO sessions(id,project,title,started_at,updated_at,model,summary) "
                "VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET project=excluded.project, title=excluded.title, "
                "updated_at=excluded.updated_at, model=excluded.model, summary=excluded.summary",
                (session_id, project or "General", title, started_at or _now(), _now(), model, summary))
            self._conn.execute("DELETE FROM turns WHERE session_id=?", (session_id,))
            if self.fts:
                self._conn.execute("DELETE FROM search_fts WHERE session_id=?", (session_id,))
            for i, t in enumerate(conversation or []):
                self._conn.execute(
                    "INSERT INTO turns(session_id,idx,role,content,ts) VALUES(?,?,?,?,?)",
                    (session_id, i, t.get("role", ""), t.get("content", ""), _now()))
                if self.fts and t.get("content"):
                    self._conn.execute("INSERT INTO search_fts(session_id,content) VALUES(?,?)",
                                       (session_id, t["content"]))
            self._conn.commit()

    def set_favourite(self, session_id, fav):
        with self._lock:
            self._conn.execute("UPDATE sessions SET favourite=? WHERE id=?",
                               (1 if fav else 0, session_id))
            self._conn.commit()

    def set_title(self, session_id, title):
        with self._lock:
            self._conn.execute("UPDATE sessions SET title=? WHERE id=?", (title, session_id))
            self._conn.commit()

    def add_tag(self, session_id, tag):
        with self._lock:
            self._conn.execute("INSERT OR IGNORE INTO tags(session_id,tag) VALUES(?,?)",
                               (session_id, tag.strip()))
            self._conn.commit()

    def remove_tag(self, session_id, tag):
        with self._lock:
            self._conn.execute("DELETE FROM tags WHERE session_id=? AND tag=?", (session_id, tag))
            self._conn.commit()

    def delete_empty_sessions(self) -> int:
        """Remove every session with no real user-authored content (chats
        started — e.g. via 'New Chat', or just opening ARIA, which logs its
        own boot greeting as an assistant turn — and closed without the
        person ever actually sending a message). A session with only an
        assistant turn (or none at all) has nothing worth keeping, and
        otherwise these pile up forever in the session list as "(empty
        session)"/"(new session)" entries. Returns the number removed."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT s.id FROM sessions s "
                "WHERE NOT EXISTS ("
                "  SELECT 1 FROM turns t WHERE t.session_id=s.id "
                "  AND t.role='user' AND TRIM(COALESCE(t.content,''))<>''"
                ")"
            ).fetchall()
            ids = [r["id"] for r in rows]
            for sid in ids:
                self._conn.execute("DELETE FROM tags WHERE session_id=?", (sid,))
                if self.fts:
                    self._conn.execute("DELETE FROM search_fts WHERE session_id=?", (sid,))
                self._conn.execute("DELETE FROM sessions WHERE id=?", (sid,))
            self._conn.commit()
        return len(ids)

    def delete_session(self, session_id):
        with self._lock:
            self._conn.execute("DELETE FROM turns WHERE session_id=?", (session_id,))
            self._conn.execute("DELETE FROM tags WHERE session_id=?", (session_id,))
            if self.fts:
                self._conn.execute("DELETE FROM search_fts WHERE session_id=?", (session_id,))
            self._conn.execute("DELETE FROM sessions WHERE id=?", (session_id,))
            self._conn.commit()

    # ── reads ─────────────────────────────────────────────────────────────
    def get_session(self, session_id):
        with self._lock:
            s = self._conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
            if not s:
                return None
            turns = self._conn.execute(
                "SELECT role,content FROM turns WHERE session_id=? ORDER BY idx ASC",
                (session_id,)).fetchall()
            tags = [r["tag"] for r in self._conn.execute(
                "SELECT tag FROM tags WHERE session_id=?", (session_id,)).fetchall()]
        d = dict(s)
        d["conversation"] = [{"role": t["role"], "content": t["content"]} for t in turns]
        d["tags"] = tags
        return d

    def list_sessions(self, project=None, favourite=None, limit=200, offset=0):
        q = ("SELECT s.id,s.project,s.title,s.updated_at,s.favourite,s.model, "
             "(SELECT COUNT(*) FROM turns t WHERE t.session_id=s.id) AS turns "
             "FROM sessions s WHERE 1=1")
        args = []
        if project and project != "All":
            q += " AND s.project=?"; args.append(project)
        if favourite:
            q += " AND s.favourite=1"
        q += " ORDER BY s.updated_at DESC LIMIT ? OFFSET ?"
        args += [limit, offset]
        with self._lock:
            rows = self._conn.execute(q, args).fetchall()
        return [dict(r) for r in rows]

    def search(self, query, limit=50):
        query = (query or "").strip()
        if not query:
            return []
        results = []
        with self._lock:
            if self.fts:
                try:
                    rows = self._conn.execute(
                        "SELECT DISTINCT f.session_id, "
                        "snippet(search_fts,1,'[',']','…',8) AS snip "
                        "FROM search_fts f WHERE search_fts MATCH ? LIMIT ?",
                        (query, limit)).fetchall()
                    ids = [(r["session_id"], r["snip"]) for r in rows]
                except sqlite3.OperationalError:
                    ids = self._like_search(query, limit)
            else:
                ids = self._like_search(query, limit)
            for sid, snip in ids:
                if any(r["id"] == sid for r in results):
                    continue
                s = self._conn.execute(
                    "SELECT id,project,title,updated_at,favourite FROM sessions WHERE id=?",
                    (sid,)).fetchone()
                if s:
                    d = dict(s); d["snippet"] = snip; results.append(d)
        return results

    def _like_search(self, query, limit):
        rows = self._conn.execute(
            "SELECT DISTINCT session_id, substr(content,1,120) AS snip FROM turns "
            "WHERE content LIKE ? LIMIT ?", (f"%{query}%", limit)).fetchall()
        return [(r["session_id"], r["snip"]) for r in rows]

    def projects(self):
        with self._lock:
            rows = self._conn.execute(
                "SELECT DISTINCT project FROM sessions ORDER BY project").fetchall()
        return [r["project"] for r in rows]

    def list_tags(self):
        with self._lock:
            rows = self._conn.execute(
                "SELECT tag, COUNT(*) AS n FROM tags GROUP BY tag ORDER BY n DESC").fetchall()
        return [(r["tag"], r["n"]) for r in rows]

    def stats(self):
        with self._lock:
            ns = self._conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
            nt = self._conn.execute("SELECT COUNT(*) FROM turns").fetchone()[0]
            np = self._conn.execute("SELECT COUNT(DISTINCT project) FROM sessions").fetchone()[0]
        return {"sessions": ns, "turns": nt, "projects": np}

    # ── migration ───────────────────────────────────────────────────────────
    def migrate_json_dir(self, sessions_dir):
        if not os.path.isdir(sessions_dir):
            return 0
        migrated = 0
        for fn in sorted(os.listdir(sessions_dir)):
            if not fn.endswith(".json"):
                continue
            try:
                with open(os.path.join(sessions_dir, fn), "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                continue
            sid = data.get("session_id") or os.path.splitext(fn)[0]
            with self._lock:
                exists = self._conn.execute("SELECT 1 FROM sessions WHERE id=?", (sid,)).fetchone()
            if exists:
                continue
            self.save_session(
                sid, data.get("project", "General"),
                data.get("conversation", []),
                started_at=data.get("session_start"),
                model=data.get("model"))
            migrated += 1
        return migrated

    def close(self):
        try:
            self._conn.close()
        except Exception:
            pass
