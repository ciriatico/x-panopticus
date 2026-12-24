"""Entities and value objects. Nothing here knows about HTTP, SQL or twscrape."""
from dataclasses import asdict, dataclass, field


class JobStatus:
    DRAFT, QUEUED, RUNNING, PAUSED, DONE = "draft", "queued", "running", "paused", "done"


class StepState:
    PENDING, RUNNING, DONE = "pending", "running", "done"
    EMPTY = "empty"            # zero results, and the control search confirmed that search was working
    UNVERIFIED = "unverified"  # zero results, not confirmed yet: must not be read as data
    SKIPPED, NOT_FOUND, PROTECTED = "skipped", "not_found", "protected"
    FINISHED = (DONE, EMPTY, SKIPPED, NOT_FOUND, PROTECTED)


# Pauses that say something is wrong with the session or with X. They hold the whole queue:
# insisting with the next job is how accounts get lost.
HOLDING_REASONS = frozenset({"rate_limit", "session_invalid", "no_session", "canary_failed",
                             "foreign_author", "incomplete", "stalled", "error"})


@dataclass
class StepPlan:
    kind: str
    target: str
    label: str
    group: str = ""
    meta: dict = field(default_factory=dict)


@dataclass
class Step(StepPlan):
    id: int = 0
    job_id: int = 0
    idx: int = 0
    state: str = StepState.PENDING
    cursor: str | None = None
    pages: int = 0
    found: int = 0
    new: int = 0
    finished_at: str | None = None


@dataclass
class Job:
    id: int
    name: str
    kind: str
    params: dict
    collection: str
    notes: str
    status: str
    reason: str
    detail: str
    created_at: str
    queued_at: str | None = None
    started_at: str | None = None
    finished_at: str | None = None


@dataclass(frozen=True)
class EnvironmentInfo:
    """One piece of research. An empty name is the one that comes with the app, not named yet."""
    id: int
    name: str
    file: str
    created_at: str
    description: str = ""


@dataclass(frozen=True)
class Page:
    """One response from X. `cursor` continues after it."""
    posts: list[dict] = field(default_factory=list)
    profiles: list[dict] = field(default_factory=list)
    cursor: str | None = None


@dataclass(frozen=True)
class SessionInfo:
    """What the cookie store says about one X account."""
    username: str
    active: bool = True
    error: str = ""
    limited_until: str | None = None


class AccountStatus:
    IN_USE, READY, LIMITED, DOWN = "in_use", "ready", "limited", "down"


@dataclass
class Account:
    """The non-secret side of an X account: what a person needs to keep track of it."""
    username: str
    added_at: str
    note: str = ""
    in_use: bool = False
    down_at: str | None = None
    down_reason: str = ""
    last_used_at: str | None = None
    requests_today: int = 0
    requests_total: int = 0


@dataclass(frozen=True)
class Settings:
    page_pause: int = 20        # seconds between two requests
    query_pause: int = 90       # seconds between two steps
    daily_warning: int = 100    # the counter turns to a warning here; nothing stops
    daily_cap: int = 0          # hard stop, 0 = none
    canary_query: str = "news"  # a control search that must always return something
    rate_limit_wait: int = 0    # minutes to wait out a rate limit, 0 = stop
    skip_done: bool = True      # do not repeat searches whose window has closed

    LIMITS = {"page_pause": (3, 3600), "query_pause": (0, 3600), "daily_warning": (0, 100000),
              "daily_cap": (0, 100000), "rate_limit_wait": (0, 60)}

    def changed(self, values: dict) -> "Settings":
        """A copy with valid changes applied. Numbers are clamped to safe limits."""
        clean = asdict(self)
        for key, value in values.items():
            if key in self.LIMITS:
                low, high = self.LIMITS[key]
                clean[key] = max(low, min(high, int(value)))
            elif key == "skip_done":
                clean[key] = bool(value)
            elif key == "canary_query" and str(value).strip():
                clean[key] = str(value).strip()[:200]
        return Settings(**clean)


def post_type(post: dict) -> str:
    if post.get("retweetedTweet") or str(post.get("rawContent", "")).startswith("RT @"):
        return "retweet"
    if post.get("inReplyToTweetId"):
        return "reply"
    return "quote" if post.get("quotedTweet") else "original"


def post_text(post: dict) -> str:
    """Everything a text search should look at, including what was reposted or quoted."""
    parts = [post.get("rawContent")] + [(post.get(k) or {}).get("rawContent") for k in ("retweetedTweet", "quotedTweet")]
    return "\n".join(x for x in parts if x)
