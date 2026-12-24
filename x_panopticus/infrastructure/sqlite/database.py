"""SQLite connection and schemas. One file, one connection, one lock."""
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

# What belongs to the person and not to a piece of research. Ids are never used again: an old
# address must not open another environment.
SHARED = """
CREATE TABLE IF NOT EXISTS environments (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, file TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS requests (at TEXT NOT NULL, day TEXT NOT NULL, op TEXT NOT NULL, account TEXT NOT NULL COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS requests_account ON requests(account, day);
CREATE TABLE IF NOT EXISTS accounts (
  username TEXT PRIMARY KEY COLLATE NOCASE, added_at TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
  in_use INTEGER NOT NULL DEFAULT 0, down_at TEXT, down_reason TEXT NOT NULL DEFAULT '');
"""

# One environment.
RESEARCH = """
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, params TEXT NOT NULL,
  collection TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, queued_at TEXT, started_at TEXT, finished_at TEXT);
CREATE TABLE IF NOT EXISTS folders (name TEXT PRIMARY KEY, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS steps (
  id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  idx INTEGER NOT NULL, kind TEXT NOT NULL, target TEXT NOT NULL, label TEXT NOT NULL,
  grp TEXT NOT NULL DEFAULT '', meta TEXT NOT NULL DEFAULT '{}', state TEXT NOT NULL DEFAULT 'pending',
  cursor TEXT, pages INTEGER NOT NULL DEFAULT 0, found INTEGER NOT NULL DEFAULT 0,
  new INTEGER NOT NULL DEFAULT 0, finished_at TEXT);
CREATE INDEX IF NOT EXISTS steps_job ON steps(job_id, idx);
CREATE INDEX IF NOT EXISTS steps_target ON steps(target, state);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY, job_id INTEGER REFERENCES jobs(id) ON DELETE CASCADE,
  at TEXT NOT NULL, level TEXT NOT NULL, code TEXT NOT NULL, info TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS events_job ON events(job_id, id);
CREATE TABLE IF NOT EXISTS requests (at TEXT NOT NULL, day TEXT NOT NULL, op TEXT NOT NULL, job_id INTEGER,
  account TEXT NOT NULL COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS tweets (
  id INTEGER PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE, date TEXT NOT NULL, type TEXT NOT NULL,
  text TEXT NOT NULL, likes INTEGER NOT NULL DEFAULT 0, retweets INTEGER NOT NULL DEFAULT 0,
  replies INTEGER NOT NULL DEFAULT 0, views INTEGER, starred INTEGER NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '', first_seen TEXT NOT NULL, raw TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS tweets_user ON tweets(username, date);
CREATE INDEX IF NOT EXISTS tweets_date ON tweets(date);
CREATE INDEX IF NOT EXISTS tweets_likes ON tweets(likes);
CREATE TABLE IF NOT EXISTS sources (
  tweet_id INTEGER NOT NULL REFERENCES tweets(id) ON DELETE CASCADE,
  origin TEXT NOT NULL, query TEXT NOT NULL, collection TEXT NOT NULL DEFAULT '',
  collected_at TEXT NOT NULL, PRIMARY KEY (tweet_id, origin, query, collection)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS sources_query ON sources(query, origin);
CREATE INDEX IF NOT EXISTS sources_collection ON sources(collection, tweet_id);
CREATE TABLE IF NOT EXISTS profiles (
  id INTEGER PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE, name TEXT, bio TEXT,
  followers INTEGER, following INTEGER, tweets INTEGER, created TEXT, protected INTEGER,
  location TEXT, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS profiles_user ON profiles(username);
CREATE TABLE IF NOT EXISTS follows (
  source TEXT NOT NULL COLLATE NOCASE, target_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
  collected_at TEXT NOT NULL, PRIMARY KEY (source, target_id)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS groupings (id INTEGER PRIMARY KEY, data TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rubrics (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, data TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS label_runs (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, rubric TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL,
  params TEXT NOT NULL, status TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, finished_at TEXT, tokens_in INTEGER NOT NULL DEFAULT 0, tokens_out INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS label_items (
  run_id INTEGER NOT NULL REFERENCES label_runs(id) ON DELETE CASCADE,
  tweet_id INTEGER NOT NULL REFERENCES tweets(id), idx INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
  labels TEXT, certainty TEXT, needs_context INTEGER, rationale TEXT, model TEXT, answered_at TEXT,
  error TEXT, detail TEXT, person TEXT, person_note TEXT NOT NULL DEFAULT '', blind INTEGER, reviewed_at TEXT,
  PRIMARY KEY (run_id, tweet_id)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS label_items_order ON label_items(run_id, idx);
CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(text, tokenize="unicode61 remove_diacritics 2");
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def today() -> str:
    """The local day, which is what a daily budget means to a person."""
    return datetime.now().date().isoformat()


class Database:
    def __init__(self, path: Path | str, shown_as: str = "", schema: str = RESEARCH):
        self.lock, self.file = threading.RLock(), shown_as or str(path)
        self.con = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("PRAGMA foreign_keys=ON")
        self.con.executescript(schema)

    def close(self):
        with self.lock:
            self.con.close()

    @contextmanager
    def tx(self):
        with self.lock:
            nested = self.con.in_transaction
            if not nested:
                self.con.execute("BEGIN IMMEDIATE")
            try:
                yield self.con
            except BaseException:
                if not nested:
                    self.con.execute("ROLLBACK")
                raise
            if not nested:
                self.con.execute("COMMIT")

    def all(self, sql: str, args=()) -> list[dict]:
        with self.lock:
            return [dict(x) for x in self.con.execute(sql, args)]

    def one(self, sql: str, args=()) -> dict | None:
        with self.lock:
            row = self.con.execute(sql, args).fetchone()
            return dict(row) if row else None

    def run(self, sql: str, args=()) -> int:
        with self.lock:
            return self.con.execute(sql, args).rowcount
