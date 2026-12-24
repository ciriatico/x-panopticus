"""Bringing files in and taking the collected data out."""
import csv
import io
import json
from collections.abc import Iterable, Iterator

from ..domain.model import StepPlan
from .ports import JobRepository, LabelRepository, NetworkRepository, PostRepository

POST_COLUMNS = ("id", "url", "date", "username", "type", "text", "likes", "retweets", "replies", "views",
                "starred", "note", "queries", "collections", "first_collected_at")
FOLLOW_COLUMNS = ("source", "target", "target_id", "name", "bio", "followers", "following", "tweets", "created",
                  "protected", "location", "collected_at")
LABEL_COLUMNS = ("order", "id", "url", "date", "username", "type", "text", "quoted_text", "model_labels", "certainty", "needs_context",
                 "rationale", "error", "person_labels", "person_note", "reviewed_blind", "rubric", "model", "answered_at")


def post_url(row: dict) -> str:
    return f"https://x.com/{row['username']}/status/{row['id']}"


def to_csv(columns: tuple, rows: Iterable[dict]) -> Iterator[str]:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, columns, extrasaction="ignore")
    buffer.write("\ufeff")  # Excel only reads accents correctly with it
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
        yield buffer.getvalue()
        buffer.seek(0)
        buffer.truncate()
    if rest := buffer.getvalue():
        yield rest


class Archive:
    def __init__(self, posts: PostRepository, network: NetworkRepository, labels: LabelRepository, jobs: JobRepository):
        self.posts, self.network, self.labels, self.jobs = posts, network, labels, jobs

    # out

    def posts_csv(self, filters: dict) -> Iterator[str]:
        def rows():
            for x in self.posts.stream(filters):
                yield {**x, "url": post_url(x), "first_collected_at": x["first_seen"],
                       "queries": " | ".join(s["query"] for s in x["sources"]),
                       "collections": " | ".join(sorted({s["collection"] for s in x["sources"]} - {""}))}

        return to_csv(POST_COLUMNS, rows())

    def posts_jsonl(self, filters: dict) -> Iterator[str]:
        """Everything X sent, plus how it was found. This file can be imported back."""
        for x in self.posts.stream(filters):
            yield json.dumps({**x["raw"], "collected_at": x["first_seen"], "sources": x["sources"],
                              "starred": bool(x["starred"]), "note": x["note"]}, ensure_ascii=False) + "\n"

    def follows_csv(self, filters: dict) -> Iterator[str]:
        return to_csv(FOLLOW_COLUMNS, ({**x, "target_id": x["id"]} for x in self.network.stream(filters)))

    def labels_csv(self, run_id: int) -> Iterator[str]:
        """One row per sampled post. `person_labels` is empty until a person decides; "none" means no category applies."""
        run = self.labels.run(run_id)

        def text(labels):
            return "" if labels is None else " | ".join(labels) or "none"

        def rows():
            for x in self.labels.stream(run_id):
                post = x["post"]
                yield {**{k: post[k] for k in ("id", "date", "username", "type", "text")}, "url": post_url(post), "order": x["idx"] + 1,
                       "quoted_text": (post["raw"].get("quotedTweet") or {}).get("rawContent") or "", "model_labels": text(x["labels"]),
                       "certainty": x["certainty"], "needs_context": x["needs_context"], "rationale": x["rationale"], "error": x["error"],
                       "person_labels": text(x["person"]), "person_note": x["person_note"], "reviewed_blind": x["blind"],
                       "rubric": run.rubric.name, "model": x["model"] or run.model, "answered_at": x["answered_at"]}

        return to_csv(LABEL_COLUMNS, rows())

    # in

    def load(self, lines: Iterable[bytes | str], name: str, collection: str = "") -> dict:
        """JSONL from this app, from twscrape, or from the scripts this app replaces. All or nothing.

        The file becomes a finished collection, with one step for each search that had found its posts.
        A file exported from several folders becomes one collection in each.
        """
        out = {"read": 0, "posts": 0, "new_posts": 0, "follows": 0, "skipped": 0}
        steps: dict[str, dict[tuple[str, str], list[int]]] = {}
        with self.posts.transaction():
            for line in lines:
                if not line.strip():
                    continue
                out["read"] += 1
                try:
                    kind, new, found_by = self._load_one(json.loads(line), name, collection)
                except (ValueError, KeyError, TypeError, AttributeError):
                    out["skipped"] += 1
                    continue
                out[kind] += 1
                if kind == "posts":
                    out["new_posts"] += new
                for i, (folder, *search) in enumerate(found_by):
                    tally = steps.setdefault(folder, {}).setdefault(tuple(search), [0, 0])
                    tally[0] += 1
                    tally[1] += new if i == 0 else 0
            for folder, searches in steps.items():
                self.jobs.record(name, folder, [(StepPlan(kind, target, f"@{target}" if kind == "following" else target, meta={"imported": True}), *tally)
                                                    for (kind, target), tally in searches.items()])
        return out

    def _load_one(self, d: dict, name: str, collection: str) -> tuple[str, int, list[tuple[str, str, str]]]:
        """(what it was, whether it is new, the folder and search of each time it was found)"""
        at = d.pop("collected_at", None) or d.pop("coletado_em", None)
        if source := d.get("seguido_por") or d.get("followed_by"):
            new = self.network.save_follows(str(source), [{
                "id": int(d["id"]), "username": str(d["username"]), "name": d.get("displayname") or d.get("name"),
                "bio": d.get("bio"), "updated_at": at,
                **{k: d.get(k) for k in ("followers", "following", "tweets", "created", "protected", "location")}}])
            return "follows", new, [(collection, "following", str(source))]

        if not (isinstance(d["id"], int) and isinstance(d["user"]["username"], str) and isinstance(d["rawContent"], str) and d["date"]):
            raise ValueError("not a post")
        sources, starred, note = d.pop("sources", None), d.pop("starred", None), d.pop("note", None)
        if not sources:
            query, replied = d.pop("query", None) or d.pop("busca", None), d.pop("resposta_a", None)
            origin = "search" if query else "replies" if replied else "import"
            sources = [{"origin": origin, "query": str(query or replied or name)}]
        new = 0
        for s in sources:
            new += self.posts.save([d], s["query"], s["origin"], collection or s.get("collection") or "", s.get("collected_at") or at)
        if starred or note:
            self.posts.mark(d["id"], bool(starred) or None, note or None)
        return "posts", int(new > 0), list(dict.fromkeys((collection or s.get("collection") or "", s["origin"], str(s["query"])) for s in sources))
