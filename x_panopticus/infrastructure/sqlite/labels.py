"""Rubrics, labelling runs and their answers."""
import json

from ...domain.labelling import Answer, LabelRun, Rubric
from ...domain.model import JobStatus
from .database import Database, now
from .repositories import SqlitePosts


def _dump(value) -> str:
    return json.dumps(value, ensure_ascii=False)


class SqliteLabels:
    SHOW = {"all": "1", "answered": "i.state='done'", "unreviewed": "i.state='done' AND i.person IS NULL", "reviewed": "i.person IS NOT NULL",
            "disagree": "i.state='done' AND i.person IS NOT NULL AND i.person <> i.labels", "doubtful": "i.certainty='doubtful'",
            "context": "i.needs_context=1", "failed": "i.state='failed'"}

    def __init__(self, db: Database, posts: SqlitePosts):
        self.db, self.posts = db, posts

    # rubrics

    def rubrics(self) -> list[dict]:
        rows = self.db.all("SELECT * FROM rubrics ORDER BY name COLLATE NOCASE")
        return [{**json.loads(x["data"]), "id": x["id"], "updated_at": x["updated_at"]} for x in rows]

    def rubric(self, rubric_id) -> Rubric | None:
        row = self.db.one("SELECT data FROM rubrics WHERE id=?", (rubric_id,))
        return Rubric.of(json.loads(row["data"])) if row else None

    def save_rubric(self, rubric, rubric_id) -> int:
        with self.db.tx() as con:
            if rubric_id:
                con.execute("UPDATE rubrics SET name=?, data=?, updated_at=? WHERE id=?", (rubric.name, _dump(rubric.data()), now(), rubric_id))
                return rubric_id
            return con.execute("INSERT INTO rubrics (name, data, created_at, updated_at) VALUES (?,?,?,?)",
                               (rubric.name, _dump(rubric.data()), now(), now())).lastrowid

    def delete_rubric(self, rubric_id):
        self.db.run("DELETE FROM rubrics WHERE id=?", (rubric_id,))

    # runs

    def _runs(self, where="1", args=()) -> list[LabelRun]:
        rows = self.db.all(
            "SELECT r.*, count(i.tweet_id) total, coalesce(sum(i.state='done'), 0) done, coalesce(sum(i.state='failed'), 0) failed,"
            " coalesce(sum(i.person IS NOT NULL), 0) reviewed"
            f" FROM label_runs r LEFT JOIN label_items i ON i.run_id = r.id WHERE {where} GROUP BY r.id ORDER BY r.id DESC", args)
        out = []
        for x in rows:
            counts = {k: x.pop(k) for k in ("total", "done", "failed", "reviewed")}
            out.append(LabelRun(**{**x, "rubric": Rubric.of(json.loads(x["rubric"])), "params": json.loads(x["params"])}, counts=counts))
        return out

    def runs(self) -> list[LabelRun]:
        return self._runs()

    def run(self, run_id) -> LabelRun | None:
        return next(iter(self._runs("r.id=?", (run_id,))), None)

    def create_run(self, name, rubric, provider, model, params, post_ids) -> int:
        with self.db.tx() as con:
            run_id = con.execute("INSERT INTO label_runs (name, rubric, provider, model, params, status, created_at) VALUES (?,?,?,?,?,?,?)",
                                 (name, _dump(rubric.data()), provider, model, _dump(params), JobStatus.DRAFT, now())).lastrowid
            con.executemany("INSERT INTO label_items (run_id, tweet_id, idx) VALUES (?,?,?)", [(run_id, x, i) for i, x in enumerate(post_ids)])
        return run_id

    def delete_run(self, run_id):
        self.db.run("DELETE FROM label_runs WHERE id=?", (run_id,))

    def set_status(self, run_id, status, reason="", detail=""):
        self.db.run("UPDATE label_runs SET status=?, reason=?, detail=?, finished_at=? WHERE id=?",
                    (status, reason, detail, now() if status == JobStatus.DONE else None, run_id))

    def recover(self):
        self.db.run("UPDATE label_runs SET status='paused', reason='restart' WHERE status='running'")

    # answers

    def post_ids(self, run_id) -> list[int]:
        return [x["tweet_id"] for x in self.db.all("SELECT tweet_id FROM label_items WHERE run_id=? ORDER BY idx", (run_id,))]

    def pending(self, run_id) -> list[int]:
        return [x["tweet_id"] for x in self.db.all("SELECT tweet_id FROM label_items WHERE run_id=? AND state='pending' ORDER BY idx", (run_id,))]

    def retry_failed(self, run_id):
        self.db.run("UPDATE label_items SET state='pending', error=NULL, detail=NULL WHERE run_id=? AND state='failed'", (run_id,))

    def save_answer(self, run_id, post_id, answer: Answer, model):
        self.db.run("UPDATE label_items SET state='done', labels=?, certainty=?, needs_context=?, rationale=?, model=?, answered_at=?,"
                    " error=NULL, detail=NULL WHERE run_id=? AND tweet_id=?",
                    (_dump(answer.labels), answer.certainty, int(answer.needs_context), answer.rationale, model, now(), run_id, post_id))

    def fail(self, run_id, post_id, code, detail):
        self.db.run("UPDATE label_items SET state='failed', error=?, detail=? WHERE run_id=? AND tweet_id=?", (code, detail, run_id, post_id))

    def add_tokens(self, run_id, tokens_in, tokens_out):
        self.db.run("UPDATE label_runs SET tokens_in=tokens_in+?, tokens_out=tokens_out+? WHERE id=?", (tokens_in, tokens_out, run_id))

    # people

    def review(self, run_id, post_id, labels, note, blind) -> bool:
        decided = labels is not None
        return bool(self.db.run("UPDATE label_items SET person=?, person_note=?, blind=?, reviewed_at=? WHERE run_id=? AND tweet_id=?",
                                (_dump(labels) if decided else None, note, int(blind) if decided else None, now() if decided else None, run_id, post_id)))

    def copy_reviews(self, from_run, to_run):
        self.db.run("UPDATE label_items SET (person, person_note, blind, reviewed_at) = (SELECT o.person, o.person_note, o.blind, o.reviewed_at"
                    " FROM label_items o WHERE o.run_id=? AND o.tweet_id=label_items.tweet_id) WHERE run_id=?", (from_run, to_run))

    def reviews(self, run_id) -> list[dict]:
        rows = self.db.all("SELECT labels, person, blind FROM label_items WHERE run_id=? AND state='done' AND person IS NOT NULL", (run_id,))
        return [{"labels": json.loads(x["labels"]), "person": json.loads(x["person"]), "blind": bool(x["blind"])} for x in rows]

    def tally(self, run_id) -> dict:
        """How many posts the model gave each label. The empty key counts posts with none."""
        out = {}
        for x in self.db.all("SELECT labels, count(*) n FROM label_items WHERE run_id=? AND state='done' GROUP BY labels", (run_id,)):
            for label in json.loads(x["labels"]) or [""]:
                out[label] = out.get(label, 0) + x["n"]
        return out

    def _items(self, rows: list[dict]) -> list[dict]:
        posts = {x["id"]: x for x in self.posts.by_ids([x["tweet_id"] for x in rows])}
        for x in rows:
            for key in ("labels", "person"):
                x[key] = json.loads(x[key]) if x[key] else None
            x["post"] = posts[x["tweet_id"]]
        return rows

    def items(self, run_id, show, label, limit, offset) -> dict:
        where, args = f"i.run_id=? AND {self.SHOW.get(show, '1')}", [run_id]
        if label:
            where += " AND EXISTS (SELECT 1 FROM json_each(i.labels) WHERE value=?)"
            args.append(label)
        total = self.db.one(f"SELECT count(*) n FROM label_items i WHERE {where}", args)["n"]
        return {"total": total, "items": self._items(self.db.all(f"SELECT i.* FROM label_items i WHERE {where} ORDER BY i.idx LIMIT ? OFFSET ?",
                                                                 (*args, limit, offset)))}

    def stream(self, run_id):
        offset = 0
        while rows := self.items(run_id, "all", "", 500, offset)["items"]:
            offset += len(rows)
            yield from rows
