"""Networks seen in what was collected: who follows whom, whom they all follow, who talks to whom."""
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from .errors import DomainError

KINDS = ("follows", "shared", "interactions")
METHODS = ("louvain", "leiden", "greedy", "propagation")  # ways of finding groups
WAYS = ("retweet", "quote", "reply", "mention")  # strongest first
WELL_COVERED = 100  # posts needed before an account's own side of the conversation is worth reading
MAX_ACCOUNTS = 800  # more than this is unreadable on a screen


@dataclass(frozen=True)
class Link:
    source: str
    target: str
    weight: int = 1


@dataclass(frozen=True)
class Place:
    """Where the drawing puts an account, from 0 to 1, and the group it fell into (0 is the largest)."""
    x: float
    y: float
    group: int


def interactions(posts: Iterable[dict], ways: Iterable[str]) -> list[Link]:
    """One link per pair, weighing how many posts connect them.

    A post counts once per person, by its strongest tie. So replying to someone is not also
    mentioning them, and the mentions inside a repost belong to whoever wrote it.
    """
    ways, weights, names = set(ways), Counter(), {}
    for post in posts:
        author, ties = post["author"], {}
        if post["retweet"]:
            ties[post["retweet"].lower()] = ("retweet", post["retweet"])
        else:
            for way, people in (("quote", [post["quote"]]), ("reply", [post["reply"]]), ("mention", post["mentions"])):
                for person in filter(None, people):
                    ties.setdefault(person.lower(), (way, person))
        for key, (way, person) in ties.items():
            if way in ways and key != author.lower():
                names.setdefault(author.lower(), author)
                names.setdefault(key, person)
                weights[author.lower(), key] += 1
    return [Link(names[a], names[b], n) for (a, b), n in weights.items()]


def strongest(links: list[Link], limit: int = MAX_ACCOUNTS) -> tuple[list[Link], int]:
    """Keeps the best connected accounts. Returns the links between them and how many accounts were left out."""
    strength = Counter()
    for x in links:
        strength[x.source] += x.weight
        strength[x.target] += x.weight
    if len(strength) <= limit:
        return links, 0
    kept = {name for name, _ in sorted(strength.items(), key=lambda x: (-x[1], x[0]))[:limit]}
    return [x for x in links if x.source in kept and x.target in kept], len(strength) - limit


def authors_behind(posts_per_author: Counter, part: float = .9) -> int:
    """How few accounts wrote most of the posts. Tells whether a network is just their stars."""
    goal, total = part * sum(posts_per_author.values()), 0
    for i, (_, n) in enumerate(posts_per_author.most_common(), 1):
        total += n
        if total >= goal:
            return i
    return 0


def check(kind: str, least: int, ways: list[str], method: str):
    if kind not in KINDS or method not in METHODS or set(ways) - set(WAYS) or (kind == "interactions" and not ways):
        raise DomainError("bad_network")
    if least < 1:
        raise DomainError("bad_number")
