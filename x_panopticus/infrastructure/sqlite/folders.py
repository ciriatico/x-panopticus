"""Folders. Their name is written on each collection and on each record of how a post was found."""
from .database import Database, now

FOUND_BY = "SELECT kind, target FROM steps WHERE job_id"


class SqliteFolders:
    def __init__(self, db: Database):
        self.db = db

    def all(self) -> list[dict]:
        """Every folder, and "" for what is in none. `loose` counts posts whose collection is no longer on record."""
        posts = self.db.all(
            "SELECT name, count(DISTINCT tweet_id) n FROM (SELECT collection name, tweet_id FROM sources UNION"
            " SELECT j.collection, o.tweet_id FROM jobs j JOIN steps s ON s.job_id = j.id"
            " JOIN sources o ON o.query = s.target AND o.origin = s.kind) GROUP BY name")
        loose = self.db.all(
            "SELECT o.collection name, count(DISTINCT o.tweet_id) n FROM sources o"
            " WHERE NOT EXISTS (SELECT 1 FROM steps s WHERE s.target = o.query AND s.kind = o.origin) GROUP BY 1")
        jobs = self.db.all("SELECT collection name, count(*) n FROM jobs GROUP BY 1")
        counts = [{x["name"]: x["n"] for x in rows} for rows in (jobs, posts, loose)]
        names = {x["name"] for x in self.db.all("SELECT name FROM folders")}.union(*counts) - {""}
        return [{"name": x, "jobs": counts[0].get(x, 0), "posts": counts[1].get(x, 0), "loose": counts[2].get(x, 0)}
                for x in [*sorted(names, key=str.casefold), ""]]

    def stored(self) -> dict:
        size = self.db.one("SELECT page_count * page_size n FROM pragma_page_count, pragma_page_size")["n"]
        return {"file": self.db.file, "bytes": size, "posts": self.db.one("SELECT count(*) n FROM tweets")["n"],
                "lists": self.db.one("SELECT count(DISTINCT source) n FROM follows")["n"]}

    def add(self, name):
        self.db.run("INSERT OR IGNORE INTO folders VALUES (?, ?)", (name, now()))

    def merge(self, name, to):
        with self.db.tx():
            if to:
                self.add(to)
            self.db.run("UPDATE jobs SET collection=? WHERE collection=?", (to, name))
            # A post may be on record in both, so the rows are replaced instead of clashing.
            self.db.run("UPDATE OR REPLACE sources SET collection=? WHERE collection=?", (to, name))
            self.db.run("DELETE FROM folders WHERE name=?", (name,))

    def move(self, job_ids, to):
        with self.db.tx():
            if to:
                self.add(to)
            for job in job_ids:
                was = self.db.one("SELECT collection FROM jobs WHERE id=?", (job,))["collection"]
                if was == to:
                    continue
                self.db.run("INSERT OR IGNORE INTO folders SELECT ?, ? WHERE ?<>''", (was, now(), was))  # an emptied folder stays
                self.db.run("UPDATE jobs SET collection=? WHERE id=?", (to, job))
                self.db.run(f"INSERT OR IGNORE INTO sources SELECT tweet_id, origin, query, ?, collected_at FROM sources"
                            f" WHERE collection=? AND (origin, query) IN ({FOUND_BY} = ?)", (to, was, job))
                # Another collection left behind may have found the same posts with the same search.
                self.db.run(f"DELETE FROM sources WHERE collection=? AND (origin, query) IN ({FOUND_BY} = ?)"
                            f" AND (origin, query) NOT IN ({FOUND_BY} IN (SELECT id FROM jobs WHERE collection=?))", (was, job, was))
