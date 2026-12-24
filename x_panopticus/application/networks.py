"""Draws a network from what is already collected. Nothing here contacts X."""
from collections import Counter
from collections.abc import Iterator

from ..domain.errors import NotFound
from ..domain.groupings import Grouping
from ..domain.networks import WELL_COVERED, Link, authors_behind, check, interactions, strongest
from .archive import to_csv
from .ports import GraphEngine, GroupingRepository, NetworkRepository, PostRepository

NO_GROUP = "#838a96"


class Networks:
    def __init__(self, network: NetworkRepository, posts: PostRepository, groupings: GroupingRepository, engine: GraphEngine):
        self.network, self.posts, self.groupings, self.engine = network, posts, groupings, engine

    def _links(self, kind: str, least: int, ways: list[str], filters: dict) -> tuple[list[Link], list[str], dict]:
        """(links, accounts whose side was collected, facts about the coverage)"""
        if kind == "interactions":
            rows = list(self.posts.ties(filters))
            written = Counter(x["author"] for x in rows)
            links = [x for x in interactions(rows, ways) if x.weight >= least]
            return links, [x for x, n in written.items() if n >= WELL_COVERED], {"posts": len(rows), "authors": len(written), "behind": authors_behind(written)}
        sources = [x["username"] for x in self.network.sources()]
        links = self.network.links_between_sources() if kind == "follows" else self.network.shared_links(least)
        return links, sources, {}

    def draw(self, kind: str, least: int = 1, ways: list[str] = (), filters: dict | None = None,
             method: str = "louvain", detail: float = 1) -> dict:
        check(kind, least, ways, method)
        links, collected, coverage = self._links(kind, least, list(ways), filters or {})
        links, left_out = strongest(links)
        names = sorted({x for link in links for x in (link.source, link.target)} | (set(collected) if kind == "follows" else set()))
        places, separation = self.engine.arrange(names, links, method, max(.1, min(10, detail)))
        own = {x.lower() for x in collected}
        got, sent = Counter(), Counter()
        for x in links:
            got[x.target] += x.weight
            sent[x.source] += x.weight
        nodes = [{"name": x, "x": places[x].x, "y": places[x].y, "group": places[x].group, "in": got[x], "out": sent[x],
                  "collected": x.lower() in own} for x in names]
        return {"nodes": nodes, "links": [[x.source, x.target, x.weight] for x in links], "left_out": left_out,
                "collected": len(collected), "separation": separation, **coverage}

    # groups made by people

    def save_grouping(self, values: dict, grouping_id: int | None = None) -> int:
        grouping = Grouping.of(values)
        if grouping_id:
            self._grouping(grouping_id)
        return self.groupings.save(grouping, grouping_id)

    def _grouping(self, grouping_id: int) -> Grouping:
        if not (found := self.groupings.get(grouping_id)):
            raise NotFound("grouping_not_found")
        return found

    # files

    def _nodes(self, graph: dict, grouping_id: int | None) -> list[dict]:
        """Accounts with both groups: the algorithm's and, when one is chosen, the person's."""
        grouping = self._grouping(grouping_id) if grouping_id else None
        out = []
        for x in graph["nodes"]:
            group, sure = (grouping and grouping.find(x["name"])) or (None, False)
            out.append({**x, "group": x["group"] + 1, "my_group": group["name"] if group else "", "decided_by_person": sure,
                        "colour": None if not grouping else group["colour"] if group else NO_GROUP})
        return out

    def gexf(self, grouping: int | None = None, **params) -> bytes:
        """For Gephi, with the positions, groups and colours of the preview."""
        graph = self.draw(**params)
        return self.engine.gexf(self._nodes(graph, grouping), [Link(*x) for x in graph["links"]])

    def ties_csv(self, **params) -> Iterator[str]:
        graph = self.draw(**params)
        return to_csv(("source", "target", "weight"), (dict(zip(("source", "target", "weight"), x)) for x in graph["links"]))

    def accounts_csv(self, grouping: int | None = None, **params) -> Iterator[str]:
        nodes = self._nodes(self.draw(**params), grouping)
        return to_csv(("account", "ties_received", "ties_sent", "collected", "algorithm_group", "my_group", "decided_by_person"),
                      ({**x, "account": x["name"], "ties_received": x["in"], "ties_sent": x["out"], "algorithm_group": x["group"]} for x in nodes))
