"""Layout, groups and Gephi files, with NetworkX."""
import io

import networkx as nx

from ..domain.networks import Link, Place

SEED = 1  # the same data always gives the same drawing
COLOURS = ("#2f6fd0", "#a88700", "#8a55c4", "#199a6b", "#c155a8", "#6f8416", "#1f9bb0", "#5b63c9")  # as in view_graph.js
OTHER = "#838a96"


def _groups(graph: nx.Graph, method: str, detail: float) -> list[set]:
    """A higher `detail` gives more and smaller groups. Label propagation has no such setting."""
    find = nx.community
    match method:
        case "leiden":  # the library's own default metric would leave every account alone
            return find.leiden_communities(graph, metric="modularity", resolution=detail, seed=SEED)
        case "greedy":
            return find.greedy_modularity_communities(graph, weight="weight", resolution=detail)
        case "propagation":
            return list(find.asyn_lpa_communities(graph, weight="weight", seed=SEED))
    return find.louvain_communities(graph, resolution=detail, seed=SEED)


class NetworkxEngine:
    def __init__(self):
        self._last = None, None  # changing how groups are found must not redo, or move, the drawing

    def arrange(self, names: list[str], links: list[Link], method: str, detail: float) -> tuple[dict[str, Place], float | None]:
        """Positions by ForceAtlas2, the layout Gephi made popular, and groups by the chosen method. Both ignore direction."""
        graph = nx.Graph()
        graph.add_nodes_from(names)
        for x in links:
            weight = graph.edges[x.source, x.target]["weight"] if graph.has_edge(x.source, x.target) else 0
            graph.add_edge(x.source, x.target, weight=weight + x.weight)
        if not graph.number_of_edges():
            return {x: Place(.5, (i + .5) / len(names), 0) for i, x in enumerate(names)}, None
        groups = sorted(map(set, _groups(graph, method, detail)), key=lambda x: (-len(x), min(x)))
        group = {name: i for i, members in enumerate(groups) for name in members}
        places = {x: Place(*at, group[x]) for x, at in self._positions(graph).items()}
        return places, float(nx.community.modularity(graph, groups))

    def _positions(self, graph: nx.Graph) -> dict[str, tuple[float, float]]:
        key = (tuple(graph.nodes), tuple(graph.edges))
        last, positions = self._last
        if key == last:
            return positions
        # Weights would glue frequent pairs on top of each other, so the layout only sees who is linked.
        at = nx.forceatlas2_layout(graph, seed=SEED, max_iter=300 if len(graph) < 400 else 150)
        xs, ys = [p[0] for p in at.values()], [p[1] for p in at.values()]
        size = max(max(xs) - min(xs), max(ys) - min(ys)) or 1
        middle = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
        positions = {x: (float((p[0] - middle[0]) / size + .5), float((p[1] - middle[1]) / size + .5)) for x, p in at.items()}
        self._last = key, positions
        return positions

    def gexf(self, nodes: list[dict], links: list[Link]) -> bytes:
        graph = nx.DiGraph()
        for x in nodes:
            colour = x["colour"] or (COLOURS[x["group"] - 1] if x["group"] <= len(COLOURS) else OTHER)
            r, g, b = bytes.fromhex(colour[1:])
            graph.add_node(x["name"], label=x["name"], algorithm_group=x["group"], my_group=x["my_group"], decided_by_person=x["decided_by_person"],
                           ties_received=x["in"], ties_sent=x["out"], collected=x["collected"],
                           viz={"position": {"x": x["x"] * 1000, "y": -x["y"] * 1000, "z": 0.0}, "color": {"r": r, "g": g, "b": b, "a": 1.0}})
        graph.add_weighted_edges_from((x.source, x.target, x.weight) for x in links)
        out = io.BytesIO()
        nx.write_gexf(graph, out)
        return out.getvalue()
