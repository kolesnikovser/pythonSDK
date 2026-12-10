"""Small, transactional, revisioned test fixture. Not the platform storage engine."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException

from metagraph_sdk import models as m


def now():
    return datetime.now(UTC).isoformat()


def dump(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def prepare(path: Path):
    path.parent.mkdir(exist_ok=True, parents=True)
    with sqlite3.connect(path) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS revisions(
            rev INTEGER PRIMARY KEY AUTOINCREMENT, stamp TEXT, author TEXT, comment TEXT);
        CREATE TABLE IF NOT EXISTS snapshots(
            bucket TEXT, id TEXT, rev INTEGER, body TEXT, PRIMARY KEY(bucket,id,rev));
        CREATE TABLE IF NOT EXISTS events(
            seq INTEGER PRIMARY KEY AUTOINCREMENT, rev INTEGER, subject TEXT, body TEXT);
        CREATE TABLE IF NOT EXISTS proposals(id TEXT PRIMARY KEY, body TEXT);
        CREATE TABLE IF NOT EXISTS identities(
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE);
        """)
    db.close()


@contextmanager
def transaction(path: Path, write=False):
    db = sqlite3.connect(path, timeout=5)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield Store(db)
    finally:
        db.close()


class Store:
    def __init__(self, db):
        self.db = db
        self.head = db.execute("SELECT coalesce(max(rev),0) FROM revisions").fetchone()[0]

    def revision(self, author, comment):
        self.head = self.db.execute(
            "INSERT INTO revisions(stamp,author,comment) VALUES (?,?,?)", (now(), author, comment)
        ).lastrowid
        return self.head

    def identity(self, name, kind="Atom"):
        self.db.execute("INSERT OR IGNORE INTO identities(name) VALUES(?)", (name,))
        number = self.db.execute("SELECT id FROM identities WHERE name=?", (name,)).fetchone()[0]
        return f"{kind}#{number}"

    def save(self, bucket, key, body):
        self.db.execute(
            "INSERT OR REPLACE INTO snapshots VALUES(?,?,?,?)",
            (bucket, str(key), self.head, dump(body)),
        )

    def snapshot(self, bucket, key, rev=None, required=True):
        row = self.db.execute(
            "SELECT body FROM snapshots WHERE bucket=? AND id=? AND rev<=? ORDER BY rev DESC LIMIT 1",
            (bucket, str(key), self.head if rev is None else rev),
        ).fetchone()
        if row:
            return json.loads(row[0])
        if required:
            raise HTTPException(404, "No snapshot at that revision")
        return None

    def latest(self, bucket, rev=None):
        # In SQLite a lone MAX() selects the body from the same (unique) row.
        rows = self.db.execute(
            "SELECT body,max(rev) FROM snapshots WHERE bucket=? AND rev<=? GROUP BY id ORDER BY id",
            (bucket, self.head if rev is None else rev),
        )
        return [json.loads(r[0]) for r in rows]

    def emit(self, subject, event_type, payload):
        event = m.Event(
            event_id=str(uuid4()),
            revision=self.head,
            event_type=event_type,
            subject_id=subject,
            timestamp_utc=now(),
            payload=payload,
        )
        self.db.execute(
            "INSERT INTO events(rev,subject,body) VALUES(?,?,?)",
            (self.head, str(subject), dump(event.wire())),
        )

    def events(self, start, end=None, subject=None):
        rows = self.db.execute(
            "SELECT body FROM events WHERE rev>=? AND rev<=? AND (? IS NULL OR subject=?) ORDER BY rev,seq",
            (start, self.head if end is None else end, subject, subject),
        )
        return [json.loads(row[0]) for row in rows]

    def element(self, key, rev=None, children=True, links=False):
        obj = self.snapshot("element", key, rev)
        if not children:
            obj["children"] = []
        if links:
            obj["links"] = [
                x
                for x in self.latest("link", rev)
                if x["active"] and key in (x["fromId"], x["toId"])
            ]
        return obj

    def patch(self, key, patch):
        obj = self.element(key)
        for child in patch.add_children:
            self.element(child)
        for name in patch.remove_attributes:
            obj["attributes"].pop(name, None)
        obj["attributes"].update({k: v.wire() for k, v in patch.set_attributes.items()})
        obj["children"] = [
            x
            for x in dict.fromkeys(obj["children"] + patch.add_children)
            if x not in patch.remove_children
        ]
        obj["revision"] = self.head
        self.save("element", key, obj)
        self.emit(key, "ElementUpdated", patch.wire())
        return m.Mutation(id=key, revision=self.head)
