"""The list of environments, and the file of each one."""
import re
import unicodedata
from pathlib import Path

from ...domain.model import EnvironmentInfo
from .database import SHARED, Database, now

FIRST = "panopticus.db"  # the only file there was before environments existed


def open_shared(folder: Path) -> Database:
    """What every environment uses. The first time, it is copied from the file that used to hold everything."""
    db = Database(folder / "app.db", schema=SHARED)
    if "description" not in {x["name"] for x in db.all("PRAGMA table_info(environments)")}:
        db.run("ALTER TABLE environments ADD COLUMN description TEXT NOT NULL DEFAULT ''")
    if (folder / FIRST).exists() and not db.one("SELECT 1 FROM environments"):
        db.run("ATTACH ? AS old", (str(folder / FIRST),))
        try:
            known = {x["name"] for x in db.all("SELECT name FROM old.sqlite_master WHERE type='table'")}
            with db.tx():
                for table, columns in (("settings", "key, value"), ("requests", "at, day, op, account"),
                                       ("accounts", "username, added_at, note, in_use, down_at, down_reason")):
                    if table in known:
                        db.run(f"INSERT INTO main.{table} ({columns}) SELECT {columns} FROM old.{table}")
                db.run("INSERT INTO environments (name, file, created_at) VALUES ('', ?, ?)", (FIRST, now()))
        finally:
            db.run("DETACH old")
    return db


class SqliteEnvironments:
    def __init__(self, db: Database, folder: Path):
        self.db, self.folder = db, folder

    def all(self) -> list[EnvironmentInfo]:
        return [EnvironmentInfo(**x) for x in self.db.all("SELECT * FROM environments ORDER BY id")]

    def add(self, name, description="") -> EnvironmentInfo:
        with self.db.tx() as con:
            file = self._new_file(name) if self.all() else FIRST
            made = con.execute("INSERT INTO environments (name, file, created_at, description) VALUES (?,?,?,?)", (name, file, now(), description)).lastrowid
        return next(x for x in self.all() if x.id == made)

    def describe(self, environment_id, name, description):
        self.db.run("UPDATE environments SET name=?, description=? WHERE id=?", (name, description, environment_id))

    def delete(self, environment_id):
        info = next(x for x in self.all() if x.id == environment_id)
        self.db.run("DELETE FROM environments WHERE id=?", (environment_id,))
        for end in ("", "-wal", "-shm"):
            (self.folder / (info.file + end)).unlink(missing_ok=True)

    def _new_file(self, name: str) -> str:
        """Named after the environment, so a person recognizes it on the disk. Never one that already exists."""
        plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
        stem = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:50] or "environment"
        taken = {x.file for x in self.all()}
        options = (f"{stem}{f'-{i}' if i > 1 else ''}.db" for i in range(1, 10 ** 6))
        return next(x for x in options if x not in taken and not (self.folder / x).exists())
