"""Turns what the user filled in into a list of steps.

A step is one thing to fetch: one search query, one timeline, one post. Planning is
pure (no network, no database) so the UI can preview it before anything is sent to X.
"""
import re
from datetime import date, timedelta

from .errors import PlanError
from .model import StepPlan

USERNAME = re.compile(r"^[A-Za-z0-9_]{1,15}$")
TWEET_ID = re.compile(r"^(?:https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/[^/\s]+/status/)?(\d{1,20})(?:[/?#].*)?$")
PROFILE_URL = re.compile(r"^https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/?(?:\?.*)?$")
SPLITS = ("none", "year", "month", "week", "day")
TIERS = (1000, 500, 200, 100, 50, 20)
MAX_STEPS = 5000


def _items(value) -> list[str]:
    """Accepts a list or free text separated by commas or new lines."""
    if isinstance(value, str):
        value = re.split(r"[,\n]", value)
    return list(dict.fromkeys(str(x).strip() for x in value or [] if str(x).strip()))


def usernames(value) -> list[str]:
    out = []
    for item in _items(value):
        match = PROFILE_URL.match(item)
        name = match.group(1) if match else item.lstrip("@")
        if not USERNAME.match(name):
            raise PlanError("bad_username", item)
        out.append(name)
    return list(dict.fromkeys(out))


def tweet_ids(value) -> list[str]:
    out = []
    for item in _items(value):
        match = TWEET_ID.match(item)
        if not match:
            raise PlanError("bad_tweet", item)
        out.append(match.group(1))
    return list(dict.fromkeys(out))


def _date(value) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise PlanError("bad_date", str(value)) from None


def _number(value) -> int | None:
    if value in (None, ""):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise PlanError("bad_number", str(value)) from None
    if number < 0:
        raise PlanError("bad_number", str(value))
    return number


def windows(since: date | None, until: date | None, split: str) -> list[tuple[date | None, date | None]]:
    """Calendar-aligned windows. `until` is exclusive, as in X's own search."""
    if split not in SPLITS:
        raise PlanError("bad_split", split)
    if since and until and since >= until:
        raise PlanError("bad_range")
    if split == "none":
        return [(since, until)]
    if not since or not until:
        raise PlanError("split_needs_dates")
    out, start = [], since
    while start < until:
        if split == "year":
            end = date(start.year + 1, 1, 1)
        elif split == "month":
            end = date(start.year + start.month // 12, start.month % 12 + 1, 1)
        else:
            end = start + timedelta(days=7 if split == "week" else 1)
        out.append((start, min(end, until)))
        start = end
        if len(out) > MAX_STEPS:
            raise PlanError("too_many_steps", str(MAX_STEPS))
    return out


def _range(since: date | None, until: date | None) -> str:
    parts = ([f"since:{since}"] if since else []) + ([f"until:{until}"] if until else [])
    return " ".join(parts)


def _quote(term: str) -> str:
    term = term.replace('"', "").strip()
    return f'"{term}"' if re.search(r"\s", term) else term


def _any_of(terms: list[str]) -> str:
    return terms[0] if len(terms) == 1 else f"({' OR '.join(terms)})" if terms else ""


def expected_authors(query: str) -> set[str] | None:
    """Who may appear in the results, or None when the query does not pin authors down.

    Used to notice a search that silently stopped respecting `from:`.
    """
    bare = re.sub(r'"[^"]*"', " ", query)
    top = re.sub(r"\([^()]*\)", " ", bare)
    if "(" in top or re.search(r"\bOR\b", top):
        return None
    pattern = r"(?<![-\w])from:@?(\w+)"
    pinned = {x.lower() for x in re.findall(pattern, top)}
    if pinned:
        return pinned
    for group in re.findall(r"\(([^()]*)\)", bare):
        terms = [x for x in group.split() if x != "OR"]
        if terms and all(re.fullmatch(pattern, x) for x in terms):
            return {re.fullmatch(pattern, x).group(1).lower() for x in terms}
    return None


def is_closed(query: str, finished_on: date) -> bool:
    """True when the query's time window had already ended, so repeating it adds nothing."""
    match = re.search(r"(?<![-\w])until:(\d{4}-\d{2}-\d{2})", query)
    return bool(match) and date.fromisoformat(match.group(1)) < finished_on


def _step(kind: str, target: str, label: str = "", group: str = "", **meta) -> StepPlan:
    return StepPlan(kind, target, label or target, group, meta)


def _plan_search(p: dict) -> list[StepPlan]:
    limit = _number(p.get("limit")) or 0
    if p.get("mode") == "raw":
        lines = [x.strip() for x in str(p.get("queries") or "").splitlines() if x.strip()]
        if not lines:
            raise PlanError("empty_query")
        return [_step("search", q, limit=limit) for q in dict.fromkeys(lines)]

    senders = [f"from:{x}" for x in usernames(p.get("accounts"))]
    base = []
    if any_words := [_quote(x) for x in _items(p.get("any_words"))]:
        base.append(_any_of(any_words))
    base += [_quote(x) for x in _items(p.get("all_words"))]
    base += [f"-{_quote(x)}" for x in _items(p.get("exclude"))]
    if to := [f"to:{x}" for x in usernames(p.get("to_accounts"))]:
        base.append(_any_of(to))
    if not senders and not base:
        raise PlanError("empty_query")
    if low := _number(p.get("min_likes")):
        base.append(f"min_faves:{low}")
    if high := _number(p.get("max_likes")):
        base.append(f"-min_faves:{high + 1}")
    if lang := str(p.get("lang") or "").strip():
        if not re.fullmatch(r"[a-z]{2,3}", lang):
            raise PlanError("bad_lang", lang)
        base.append(f"lang:{lang}")

    if not senders:
        heads = [""]
    elif p.get("per_account", True):
        heads = senders
    else:
        heads = [_any_of(senders)]
    steps = []
    for head in heads:
        for a, b in windows(_date(p.get("since")), _date(p.get("until")), p.get("split") or "none"):
            query = " ".join(x for x in [head, *base, _range(a, b)] if x)
            steps.append(_step("search", query, limit=limit))
    return steps


def _plan_top(p: dict) -> list[StepPlan]:
    """Most-liked posts, window by window, going down in likes until each has enough.

    The two upper bands always run. The lower ones run only while the window is short of
    `goal`. A probe (any number of likes) follows an empty top band, so that a window with
    no posts at all costs two requests instead of six.
    """
    names = usernames(p.get("accounts"))
    if not names:
        raise PlanError("no_accounts")
    since, until = _date(p.get("since")), _date(p.get("until"))
    if not since or not until:
        raise PlanError("needs_dates")
    goal = _number(p.get("goal"))
    goal = 5 if goal is None else goal
    steps = []
    for name in names:
        for a, b in windows(since, until, p.get("split") or "month"):
            group, span = f"{name} {a}", _range(a, b)
            steps.append(_step("search", f"from:{name} min_faves:{TIERS[0]} {span}", group=group, tier=TIERS[0]))
            steps.append(_step("search", f"from:{name} {span}", group=group, tier="probe"))
            for high, low in zip(TIERS, TIERS[1:]):
                query = f"from:{name} min_faves:{low} -min_faves:{high} {span}"
                steps.append(_step("search", query, group=group, tier=low, goal=0 if low >= 500 else goal))
            if len(steps) > MAX_STEPS:
                raise PlanError("too_many_steps", str(MAX_STEPS))
    return steps


def plan(kind: str, params: dict) -> list[StepPlan]:
    limit = _number(params.get("limit")) or 0
    if kind == "search":
        steps = _plan_search(params)
    elif kind == "top":
        steps = _plan_top(params)
    elif kind in ("timeline", "following"):
        names = usernames(params.get("accounts"))
        if not names:
            raise PlanError("no_accounts")
        steps = [_step(kind, name, f"@{name}", limit=limit) for name in names]
    elif kind in ("tweets", "replies"):
        ids = tweet_ids(params.get("tweets"))
        if not ids:
            raise PlanError("no_tweets")
        steps = [_step("tweet" if kind == "tweets" else "replies", x, limit=limit) for x in ids]
    else:
        raise PlanError("bad_kind", kind)
    if len(steps) > MAX_STEPS:
        raise PlanError("too_many_steps", str(MAX_STEPS))
    return steps
