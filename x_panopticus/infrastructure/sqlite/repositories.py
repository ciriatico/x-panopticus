"""Repositories over SQLite, one per port in `application.ports`."""
import json
import re
from dataclasses import asdict
from datetime import date

from ...domain.model import Account, Job, JobStatus, Settings, Step, StepPlan, StepState, post_text, post_type
from ...domain.groupings import Grouping
from ...domain.networks import Link
from ...domain.planning import is_closed
from .database import Database, now, today


def fts_query(text: str) -> str:
    """User text to FTS5 syntax: every term is quoted, so punctuation is never an operator."""
    out = []
    for token in re.findall(r'"[^"]*"|\S+', text):
        if token == "OR":
            if out and out[-1] != "OR":
                out.append("OR")
            continue
        prefix = token.endswith("*")
        word = token.strip('"*').replace('"', "")
        if re.search(r"\w", word):
            out.append(f'"{word}"' + ("*" if prefix else ""))
    if out and out[-1] == "OR":
        out.pop()
    return " ".join(out)


class SqliteSettings:
    def __init__(self, db: Database):
        self.db = db

    def _get(self, key, default):
        row = self.db.one("SELECT value FROM settings WHERE key=?", (key,))
        return json.loads(row["value"]) if row else default

    def _put(self, key, value):
        self.db.run("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, json.dumps(value)))

    def load(self) -> Settings:
        return Settings().changed(self._get("settings", {}))

    def store(self, settings: Settings):
        self._put("settings", asdict(settings))

    def hold(self) -> str:
        return self._get("hold", "")

    def set_hold(self, reason: str):
        self._put("hold", reason)


class SqliteRequestLog:
    def __init__(self, db: Database):
        self.db = db

    def record(self, op: str, account: str):
        self.db.run("INSERT INTO requests (at, day, op, account) VALUES (?,?,?,?)", (now(), today(), op, account))

    def today(self, account: str) -> int:
        return self.db.one("SELECT count(*) n FROM requests WHERE account=? AND day=?", (account, today()))["n"]


class SqliteAccounts:
    def __init__(self, db: Database):
        self.db = db

    def list(self) -> list[Account]:
        rows = self.db.all("SELECT a.*, max(r.at) last_used_at, count(r.at) requests_total, coalesce(sum(r.day=?), 0) requests_today"
                           " FROM accounts a LEFT JOIN requests r ON r.account = a.username GROUP BY a.username"
                           " ORDER BY a.in_use DESC, a.down_at IS NOT NULL, a.added_at", (today(),))
        return [Account(**{**x, "in_use": bool(x["in_use"])}) for x in rows]

    def add(self, username: str):
        """New, or known with fresh cookies: either way it is not down any more."""
        self.db.run("INSERT INTO accounts (username, added_at) VALUES (?,?)"
                    " ON CONFLICT(username) DO UPDATE SET down_at=NULL, down_reason=''", (username, now()))

    def update(self, username: str, **values):
        columns = ", ".join(f"{k}=?" for k in values)
        self.db.run(f"UPDATE accounts SET {columns} WHERE username=?", (*values.values(), username))

    def set_in_use(self, username: str | None):
        self.db.run("UPDATE accounts SET in_use = (username = ?)", (username or "",))

    def delete(self, username: str):
        self.db.run("DELETE FROM accounts WHERE username=?", (username,))


class SqliteJobs:
    def __init__(self, db: Database):
        self.db = db

    def create(self, name, kind, params, steps: list[StepPlan], collection, notes, queue) -> int:
        with self.db.tx() as con:
            job_id = con.execute(
                "INSERT INTO jobs (name, kind, params, collection, notes, status, created_at, queued_at) VALUES (?,?,?,?,?,?,?,?)",
                (name, kind, json.dumps(params, ensure_ascii=False), collection, notes,
                 JobStatus.QUEUED if queue else JobStatus.DRAFT, now(), now() if queue else None)).lastrowid
            con.executemany(
                "INSERT INTO steps (job_id, idx, kind, target, label, grp, meta) VALUES (?,?,?,?,?,?,?)",
                [(job_id, i, s.kind, s.target, s.label, s.group, json.dumps(s.meta)) for i, s in enumerate(steps)])
        return job_id

    def get(self, job_id: int) -> Job | None:
        row = self.db.one("SELECT * FROM jobs WHERE id=?", (job_id,))
        return Job(**{**row, "params": json.loads(row["params"])}) if row else None

    def summaries(self) -> list[dict]:
        rows = self.db.all(
            "SELECT j.*, count(s.id) steps, coalesce(sum(s.state IN ('done','empty','skipped','not_found','protected')), 0) finished,"
            " coalesce(sum(s.found), 0) found, coalesce(sum(s.new), 0) new,"
            " (SELECT count(*) FROM requests r WHERE r.job_id = j.id) requests,"
            " coalesce(max(s.kind <> 'following'), 0) has_posts"
            " FROM jobs j LEFT JOIN steps s ON s.job_id = j.id GROUP BY j.id ORDER BY j.id DESC")
        return [{**x, "params": json.loads(x["params"])} for x in rows]

    def record(self, name, collection, steps: list[tuple[StepPlan, int, int]]) -> int:
        with self.db.tx():
            job_id = self.create(name, "import", {}, [x[0] for x in steps], collection, "", False)
            for step, (_, found, new) in zip(self.steps(job_id), steps):
                self.update_step(step.id, state=StepState.DONE, found=found, new=new)
            self.set_status(job_id, JobStatus.DONE)
        return job_id

    def rename(self, job_id, name):
        self.db.run("UPDATE jobs SET name=? WHERE id=?", (name, job_id))

    def count_request(self, job_id, op, account):
        self.db.run("INSERT INTO requests (at, day, op, job_id, account) VALUES (?,?,?,?,?)", (now(), today(), op, job_id, account))

    def next_queued(self) -> Job | None:
        row = self.db.one("SELECT id FROM jobs WHERE status='queued' ORDER BY queued_at, id LIMIT 1")
        return self.get(row["id"]) if row else None

    def set_status(self, job_id, status, reason="", detail=""):
        stamp = {JobStatus.QUEUED: "queued_at", JobStatus.DONE: "finished_at"}.get(status)
        if status == JobStatus.RUNNING:
            self.db.run("UPDATE jobs SET started_at=coalesce(started_at, ?) WHERE id=?", (now(), job_id))
        elif stamp:
            self.db.run(f"UPDATE jobs SET {stamp}=? WHERE id=?", (now(), job_id))
        self.db.run("UPDATE jobs SET status=?, reason=?, detail=? WHERE id=?", (status, reason, detail, job_id))

    def delete(self, job_id):
        """Removes the plan and its log. Collected posts stay."""
        self.db.run("DELETE FROM jobs WHERE id=?", (job_id,))

    def recover(self):
        """After a crash or restart: whatever was running is paused, with its place kept."""
        self.db.run("UPDATE steps SET state='pending' WHERE state='running'")
        self.db.run("UPDATE jobs SET status='paused', reason='restart' WHERE status='running'")

    def requeue(self, reason: str) -> int:
        return self.db.run("UPDATE jobs SET status='queued', reason='', detail='' WHERE status='paused' AND reason=?", (reason,))

    def steps(self, job_id) -> list[Step]:
        out = []
        for x in self.db.all("SELECT * FROM steps WHERE job_id=? ORDER BY idx", (job_id,)):
            out.append(Step(group=x.pop("grp"), meta=json.loads(x.pop("meta")), **x))
        return out

    def update_step(self, step_id, **values):
        if "meta" in values:
            values["meta"] = json.dumps(values["meta"])
        if values.get("state") in StepState.FINISHED:
            values["finished_at"] = now()
        columns = ", ".join(f"{k}=?" for k in values)
        self.db.run(f"UPDATE steps SET {columns} WHERE id=?", (*values.values(), step_id))

    def done_before(self, step: Step) -> dict | None:
        """The same search, completed after its window had closed. Its result cannot change."""
        rows = self.db.all("SELECT state, found, finished_at, meta FROM steps WHERE target=? AND kind=? AND id<>?"
                           " AND state IN ('done','empty') ORDER BY finished_at DESC", (step.target, step.kind, step.id))
        for row in rows:
            meta = json.loads(row["meta"])
            same = all(meta.get(k) == step.meta.get(k) for k in ("limit", "tier"))
            if same and is_closed(step.target, date.fromisoformat(row["finished_at"][:10])):
                return row
        return None

    def log(self, job_id, code, level="info", **info):
        self.db.run("INSERT INTO events (job_id, at, level, code, info) VALUES (?,?,?,?,?)",
                    (job_id, now(), level, code, json.dumps(info, ensure_ascii=False)))

    def events(self, job_id, limit=200) -> list[dict]:
        rows = self.db.all("SELECT at, level, code, info FROM events WHERE job_id=? ORDER BY id DESC LIMIT ?", (job_id, limit))
        return [{**x, "info": json.loads(x["info"])} for x in rows]


class SqlitePosts:
    SORTS = {"newest": "t.date DESC, t.id DESC", "oldest": "t.date, t.id", "likes": "t.likes DESC, t.id DESC",
             "likes_asc": "t.likes, t.id DESC", "reposts": "t.retweets DESC, t.id DESC", "reposts_asc": "t.retweets, t.id DESC",
             "replies": "t.replies DESC, t.id DESC", "replies_asc": "t.replies, t.id DESC",
             "account": "t.username COLLATE NOCASE, t.id DESC", "account_desc": "t.username COLLATE NOCASE DESC, t.id DESC",
             "collected": "t.first_seen DESC, t.id DESC"}

    def __init__(self, db: Database):
        self.db = db

    def transaction(self):
        return self.db.tx()

    def save(self, posts, query, origin, collection="", collected_at=None) -> int:
        """Stores each post once and remembers every query that found it.

        Returns how many were new to the whole archive.
        """
        new = 0
        with self.db.tx() as con:
            for post in posts:
                at = collected_at or now()
                if not con.execute("SELECT 1 FROM tweets WHERE id=?", (post["id"],)).fetchone():
                    con.execute(
                        "INSERT INTO tweets (id, username, date, type, text, likes, retweets, replies, views, raw, first_seen)"
                        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (post["id"], post["user"]["username"], str(post["date"]), post_type(post), post.get("rawContent") or "",
                         post.get("likeCount") or 0, post.get("retweetCount") or 0, post.get("replyCount") or 0,
                         post.get("viewCount"), json.dumps(post, ensure_ascii=False, default=str), at))
                    con.execute("INSERT INTO search (rowid, text) VALUES (?, ?)", (post["id"], post_text(post)))
                    new += 1
                con.execute("INSERT OR IGNORE INTO sources VALUES (?,?,?,?,?)", (post["id"], origin, query, collection, at))
        return new

    @staticmethod
    def _where(f: dict) -> tuple[str, list]:
        where, args = ["1"], []

        def add(sql, *values):
            where.append(sql)
            args.extend(values)

        if text := (f.get("text") or "").strip():
            match = fts_query(text)
            add("t.id IN (SELECT rowid FROM search WHERE search MATCH ?)", match) if match else add("0")
        if f.get("author"):
            add("t.username = ?", f["author"].lstrip("@"))
        if f.get("since"):
            add("t.date >= ?", f["since"])
        if f.get("until"):
            add("t.date < ?", f["until"])
        if f.get("min_likes"):
            add("t.likes >= ?", f["min_likes"])
        if f.get("type") == "own":
            add("t.type <> 'retweet'")
        elif f.get("type"):
            add("t.type = ?", f["type"])
        if f.get("starred"):
            add("t.starred = 1")
        if f.get("noted"):
            add("t.note <> ''")
        if f.get("collection"):
            # Also what its collections reused from an earlier one, which is on record only under the first folder.
            add("t.id IN (SELECT tweet_id FROM sources WHERE collection = ? UNION SELECT o.tweet_id FROM jobs j JOIN steps s ON s.job_id = j.id"
                " JOIN sources o ON o.query = s.target AND o.origin = s.kind WHERE j.collection = ?)", f["collection"], f["collection"])
        if f.get("job"):
            ids = [int(x) for x in str(f["job"]).split(",") if x]
            add("t.id IN (SELECT o.tweet_id FROM steps s JOIN sources o ON o.query = s.target AND o.origin = s.kind"
                f" WHERE s.job_id IN ({','.join('?' * len(ids))}))", *ids)
        return " AND ".join(where), args

    def _hydrate(self, row: dict) -> dict:
        row["raw"] = json.loads(row["raw"])
        row["sources"] = self.db.all("SELECT origin, query, collection, collected_at FROM sources WHERE tweet_id=?"
                                     " ORDER BY collected_at", (row["id"],))
        return row

    def page(self, filters, sort, limit, offset) -> dict:
        where, args = self._where(filters)
        rows = self.db.all(f"SELECT t.* FROM tweets t WHERE {where} ORDER BY {self.SORTS.get(sort, self.SORTS['newest'])}"
                           " LIMIT ? OFFSET ?", (*args, limit, offset))
        return {"items": [self._hydrate(x) for x in rows]}

    def overview(self, filters) -> dict:
        where, args = self._where(filters)
        months = self.db.all(f"SELECT substr(t.date, 1, 7) month, count(*) n FROM tweets t WHERE {where} GROUP BY 1 ORDER BY 1", args)
        return {"total": sum(x["n"] for x in months), "months": months}

    def facets(self) -> dict:
        return {
            "authors": self.db.all("SELECT username, count(*) n FROM tweets GROUP BY username ORDER BY n DESC LIMIT 200"),
            "collections": self.db.all("SELECT collection name, count(DISTINCT tweet_id) n FROM sources WHERE collection<>''"
                                       " GROUP BY collection ORDER BY collection")}

    def mark(self, post_id, starred, note) -> bool:
        done = 0
        if starred is not None:
            done = self.db.run("UPDATE tweets SET starred=? WHERE id=?", (int(starred), post_id))
        if note is not None:
            done = self.db.run("UPDATE tweets SET note=? WHERE id=?", (note, post_id))
        return bool(done)

    SPLITS = {"author": "lower(t.username)", "year": "substr(t.date, 1, 4)", "month": "substr(t.date, 1, 7)"}

    def candidates(self, filters, split) -> list[tuple[int, str]]:
        """Ids that match, each with the group a sample should be split by."""
        where, args = self._where(filters)
        return [(x["id"], x["grp"]) for x in self.db.all(f"SELECT t.id, {self.SPLITS.get(split, repr(''))} grp FROM tweets t WHERE {where}", args)]

    def ties(self, filters):
        """Who each post is about: reposted, quoted, replied to and mentioned."""
        where, args = self._where(filters)
        name = "json_extract(t.raw, '$.{}.username')".format
        for x in self.db.all(f"SELECT t.username author, {name('inReplyToUser')} reply, {name('quotedTweet.user')} quote, t.type, t.text,"
                             f" {name('retweetedTweet.user')} retweet, json_extract(t.raw, '$.mentionedUsers') mentions FROM tweets t WHERE {where}", args):
            if x["type"] == "retweet" and not x["retweet"]:  # X sometimes leaves the original out
                found = re.match(r"RT @(\w+)", x["text"])
                x["retweet"] = found and found[1]
            x["mentions"] = [m["username"] for m in json.loads(x["mentions"] or "[]") if m.get("username")]
            yield x

    def by_ids(self, ids) -> list[dict]:
        """In the order asked for."""
        rows = {x["id"]: x for x in self.db.all(f"SELECT * FROM tweets WHERE id IN ({','.join('?' * len(ids))})", ids)}
        return [self._hydrate(rows[x]) for x in ids if x in rows]

    def stream(self, filters):
        """All matches in chronological order, in batches, so exports do not hold the lock."""
        where, args = self._where(filters)
        last = ("", 0)
        while True:
            rows = self.db.all(f"SELECT t.* FROM tweets t WHERE {where} AND (t.date, t.id) > (?, ?) ORDER BY t.date, t.id LIMIT 500",
                               (*args, *last))
            if not rows:
                return
            last = (rows[-1]["date"], rows[-1]["id"])
            yield from (self._hydrate(x) for x in rows)


class SqliteNetwork:
    COLUMNS = ("id", "username", "name", "bio", "followers", "following", "tweets", "created", "protected", "location", "updated_at")

    def __init__(self, db: Database):
        self.db = db

    def save_profile(self, profile):
        values = {**profile, "protected": int(bool(profile.get("protected"))), "updated_at": profile.get("updated_at") or now()}
        changes = ", ".join(f"{c}=excluded.{c}" for c in self.COLUMNS[1:])
        self.db.run(f"INSERT INTO profiles ({', '.join(self.COLUMNS)}) VALUES ({', '.join('?' * len(self.COLUMNS))})"
                    f" ON CONFLICT(id) DO UPDATE SET {changes} WHERE excluded.updated_at >= profiles.updated_at",
                    [values.get(c) for c in self.COLUMNS])

    def save_follows(self, source, profiles) -> int:
        added = 0
        with self.db.tx():
            for profile in profiles:
                self.save_profile(profile)
                added += self.db.run("INSERT OR IGNORE INTO follows VALUES (?,?,?)",
                                     (source, profile["id"], profile.get("updated_at") or now()))
        return added

    @staticmethod
    def _where(f: dict) -> tuple[str, list]:
        where, args = ["1"], []
        if f.get("source"):
            where.append("f.source = ?")
            args.append(f["source"].lstrip("@"))
        if text := (f.get("text") or "").strip():
            where.append("(p.username LIKE ? OR p.name LIKE ? OR p.bio LIKE ?)")
            args += [f"%{text}%"] * 3
        return " AND ".join(where), args

    def page(self, filters, limit, offset) -> dict:
        where, args = self._where(filters)
        base = f"FROM profiles p JOIN follows f ON f.target_id = p.id WHERE {where}"
        rows = self.db.all(f"SELECT p.*, group_concat(f.source, ' ') followed_by, count(*) n {base} GROUP BY p.id"
                           " ORDER BY n DESC, p.followers DESC LIMIT ? OFFSET ?", (*args, limit, offset))
        return {"items": rows, "total": self.db.one(f"SELECT count(DISTINCT p.id) n {base}", args)["n"]}

    def links_between_sources(self) -> list[Link]:
        """Only between accounts whose lists were collected, which is where a missing link means something."""
        return [Link(x["a"], x["b"]) for x in self.db.all(
            "SELECT DISTINCT f.source a, s.source b FROM follows f JOIN profiles p ON p.id = f.target_id"
            " JOIN (SELECT DISTINCT source FROM follows) s ON s.source = p.username WHERE f.source <> s.source ORDER BY 1, 2")]

    def shared_links(self, least) -> list[Link]:
        """From each collected account to the accounts that at least so many of them follow."""
        names = {x["username"].lower(): x["username"] for x in self.sources()}
        return [Link(x["a"], names.get(x["b"].lower(), x["b"])) for x in self.db.all(
            "SELECT f.source a, p.username b FROM follows f JOIN profiles p ON p.id = f.target_id WHERE f.target_id IN"
            " (SELECT target_id FROM follows GROUP BY target_id HAVING count(*) >= ?) ORDER BY 1, 2", (least,))]

    def sources(self) -> list[dict]:
        return self.db.all("SELECT source username, count(*) n FROM follows GROUP BY source ORDER BY source COLLATE NOCASE")

    def stream(self, filters):
        where, args = self._where(filters)
        yield from self.db.all(f"SELECT f.source, p.username target, p.*, f.collected_at FROM follows f JOIN profiles p"
                               f" ON p.id = f.target_id WHERE {where} ORDER BY f.source, p.username", args)


class SqliteGroupings:
    def __init__(self, db: Database):
        self.db = db

    def list(self) -> list[dict]:
        return [{**json.loads(x["data"]), "id": x["id"]} for x in self.db.all("SELECT * FROM groupings ORDER BY id")]

    def get(self, grouping_id) -> Grouping | None:
        row = self.db.one("SELECT data FROM groupings WHERE id=?", (grouping_id,))
        return Grouping.of(json.loads(row["data"])) if row else None

    def save(self, grouping, grouping_id) -> int:
        data = json.dumps(grouping.data(), ensure_ascii=False)
        with self.db.tx() as con:
            if grouping_id:
                con.execute("UPDATE groupings SET data=?, updated_at=? WHERE id=?", (data, now(), grouping_id))
                return grouping_id
            return con.execute("INSERT INTO groupings (data, updated_at) VALUES (?,?)", (data, now())).lastrowid

    def delete(self, grouping_id):
        self.db.run("DELETE FROM groupings WHERE id=?", (grouping_id,))
