import json
import sqlite3
import uuid
from pathlib import Path

from .workspace import clean


class Sessions:
    def __init__(self, home, root):
        self.root = str(root.resolve())
        self.db = sqlite3.connect(home / "sessions.db")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS sessions(
          id TEXT PRIMARY KEY, root TEXT, state TEXT, updated TEXT);
        CREATE TABLE IF NOT EXISTS changes(
          seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT REFERENCES sessions ON DELETE CASCADE,
          path TEXT, original TEXT, expected TEXT);
        CREATE TABLE IF NOT EXISTS events(
          id TEXT REFERENCES sessions ON DELETE CASCADE,
          at TEXT DEFAULT CURRENT_TIMESTAMP, kind TEXT, value TEXT);
        """)

    def start(self):
        sid = uuid.uuid4().hex[:16]
        with self.db:
            self.db.execute("INSERT INTO sessions VALUES(?,?,?,CURRENT_TIMESTAMP)",
                            (sid, self.root, "started"))
        return sid

    def list(self):
        return self.db.execute("SELECT id,state,updated FROM sessions WHERE root=? ORDER BY updated DESC",
                               (self.root,)).fetchall()

    def check(self, sid):
        if not self.db.execute("SELECT 1 FROM sessions WHERE root=? AND id=?",
                               (self.root, sid)).fetchone():
            raise ValueError("Unknown session for this workspace")

    def log(self, sid, kind, value):
        self.check(sid)
        with self.db:
            self.db.execute("INSERT INTO events(id,kind,value) VALUES(?,?,?)",
                            (sid, kind, clean(value)))
            self.db.execute("UPDATE sessions SET state=?,updated=CURRENT_TIMESTAMP WHERE id=?",
                            (kind, sid))

    def history(self, sid):
        self.check(sid)
        return self.db.execute("SELECT at,kind,value FROM events WHERE id=? ORDER BY rowid",
                               (sid,)).fetchall()

    def delete(self, sid):
        self.check(sid)
        with self.db:
            self.db.execute("DELETE FROM sessions WHERE id=?", (sid,))

    def decision(self, sid, operation, allowed):
        record = [sid, operation, allowed]
        audit = Path(self.db.execute("PRAGMA database_list").fetchone()[2]).with_name("audit.jsonl")
        with audit.open("a") as log:
            import time
            log.write(json.dumps([time.time(), *record]) + "\n")
        self.log(sid, "approved" if allowed else "denied", operation)

    def save_change(self, sid, path, before, after):
        from .workspace import digest
        self.check(sid)
        with self.db:
            return self.db.execute(
                "INSERT INTO changes(id,path,original,expected) VALUES(?,?,?,?)",
                (sid, path, before, digest(after))).lastrowid

    def undo(self, sid, confirm, show, since=0, all_changes=False):
        from .workspace import snapshot, change, digest
        self.check(sid)
        rows = self.db.execute(
            "SELECT seq,path,original,expected FROM changes WHERE id=? AND seq>? ORDER BY seq DESC",
            (sid, since)).fetchall()
        for seq, path, original, expected in rows:
            current = snapshot(Path(self.root)).get(path)
            if current != original:
                if digest(current) != expected:
                    raise PermissionError("Undo stopped. File changed independently: " + path)
                def approve(message):
                    allowed = confirm("Restore checkpoint?\n" + message)
                    self.decision(sid, "restore " + path, allowed)
                    return allowed
                change(Path(self.root), path, current, original, approve)
                self.log(sid, "restored", path)
                show("Restored " + path)
            with self.db:
                self.db.execute("DELETE FROM changes WHERE seq=?", (seq,))
            if current != original and not all_changes:
                return
        if not rows:
            show("No changes to undo")

    def marker(self, sid):
        self.check(sid)
        return self.db.execute("SELECT COALESCE(MAX(seq),0) FROM changes WHERE id=?", (sid,)).fetchone()[0]
