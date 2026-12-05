import itertools
import math
import random

import pytest

import networkx as nx


@pytest.fixture
def grid_ot():
    """A small substation attack graph with two entries."""
    G = nx.DiGraph()
    edges = [
        ("internet", "vpn", 4, 0.3, 2),
        ("internet", "workstation", 2, 0.4, 3),
        ("workstation", "historian", 3, 0.3, 1),
        ("workstation", "jump", 5, 0.2, 2),
        ("vpn", "jump", 3, 0.4, 2),
        ("historian", "scada", 5, 0.2, 1),
        ("jump", "scada", 2, 0.6, 4),
        ("scada", "gateway", 1, 0.9, 5),
        ("contractor", "station hmi", 2, 0.5, 1),
        ("gateway", "relay", 3, 0.5, 3),
        ("station hmi", "relay", 3, 0.5, 2),
        ("gateway", "bay", 2, 0.7, 2),
        ("station hmi", "bay", 1, 0.8, 1),
    ]
    for u, v, cost, p, h in edges:
        G.add_edge(u, v, cost=cost, probability=p, hardening_cost=h)
    return G


def random_attack_graph(seed, n=9, p=0.3):
    rng = random.Random(seed)
    G = nx.gnp_random_graph(n, p, seed=seed, directed=True)
    for u, v in G.edges:
        G.edges[u, v].update(
            cost=rng.randint(1, 9),
            probability=rng.choice([0.1, 0.25, 0.5, 0.8, 1.0]),
            hardening_cost=rng.randint(1, 5),
        )
    for v in G:
        G.nodes[v]["hardening_cost"] = rng.randint(1, 5)
    return G


def reachable(G, entries, targets):
    seen = set()
    for e in entries:
        seen |= nx.descendants(G, e) | {e}
    return bool(seen & set(targets))


class TestInputs:
    @pytest.mark.parametrize(
        "func",
        [
            lambda G, s: nx.cheapest_attack_paths(G, s, "relay"),
            lambda G, s: nx.most_likely_attack_paths(G, s, "relay"),
            lambda G, s: nx.choke_points(G, s, "relay"),
            lambda G, s: nx.defense_cut(G, s, "relay"),
            lambda G, s: nx.blast_radius(G, s),
        ],
    )
    def test_bad_entries(self, grid_ot, func):
        with pytest.raises(nx.NodeNotFound):
            func(grid_ot, "mars")
        with pytest.raises(nx.NodeNotFound):
            func(grid_ot, ["internet", "mars"])
        with pytest.raises(nx.NodeNotFound):
            func(grid_ot, 42)
        with pytest.raises(nx.NetworkXError, match="at least one"):
            func(grid_ot, [])

    def test_bad_target(self, grid_ot):
        with pytest.raises(nx.NodeNotFound, match="target"):
            nx.choke_points(grid_ot, "internet", "mars")
        with pytest.raises(nx.NodeNotFound, match="target"):
            nx.cheapest_attack_paths(grid_ot, "internet", ["relay", "mars"])

    @pytest.mark.parametrize(
        "func",
        [
            nx.cheapest_attack_paths,
            nx.most_likely_attack_paths,
            nx.choke_points,
            nx.defense_cut,
        ],
    )
    @pytest.mark.parametrize("graph_type", [nx.Graph, nx.MultiDiGraph])
    def test_not_implemented(self, func, graph_type):
        G = nx.path_graph(3, create_using=graph_type)
        with pytest.raises(nx.NetworkXNotImplemented):
            func(G, 0, 2)

    @pytest.mark.parametrize("graph_type", [nx.Graph, nx.MultiDiGraph])
    def test_blast_radius_not_implemented(self, graph_type):
        with pytest.raises(nx.NetworkXNotImplemented):
            nx.blast_radius(nx.path_graph(3, create_using=graph_type), 0)


class TestCheapest:
    def test_two_entries(self, grid_ot):
        result = nx.cheapest_attack_paths(
            grid_ot, ["internet", "contractor"], ["relay", "bay", "scada"]
        )
        assert result["bay"] == {
            "cost": 3,
            "path": ["contractor", "station hmi", "bay"],
        }
        # Two paths tie at cost 9 for scada.
        assert result["scada"]["cost"] == 9
        assert nx.path_weight(grid_ot, result["scada"]["path"], "cost") == 9
        assert list(result) == ["bay", "relay", "scada"]

    def test_unreachable_left_out(self, grid_ot):
        grid_ot.add_node("island")
        result = nx.cheapest_attack_paths(grid_ot, "internet", ["island", "relay"])
        assert list(result) == ["relay"]

    def test_missing_cost_is_one(self):
        G = nx.DiGraph([(0, 1), (1, 2)])
        assert nx.cheapest_attack_paths(G, 0, 2)[2]["cost"] == 2

    @pytest.mark.parametrize("seed", range(10))
    def test_against_simple_paths(self, seed):
        G = random_attack_graph(seed)
        result = nx.cheapest_attack_paths(G, [0, 1], [7, 8])
        for t in (7, 8):
            costs = [
                nx.path_weight(G, p, "cost")
                for e in (0, 1)
                for p in nx.all_simple_paths(G, e, t)
            ]
            if not costs:
                assert t not in result
            else:
                assert result[t]["cost"] == min(costs)
                assert nx.path_weight(G, result[t]["path"], "cost") == min(costs)


class TestMostLikely:
    def test_grid(self, grid_ot):
        result = nx.most_likely_attack_paths(grid_ot, "internet", "bay")
        assert result["bay"]["path"] == [
            "internet",
            "vpn",
            "jump",
            "scada",
            "gateway",
            "bay",
        ]
        assert result["bay"]["probability"] == pytest.approx(
            0.3 * 0.4 * 0.6 * 0.9 * 0.7
        )

    def test_zero_probability_edge_unused(self):
        G = nx.DiGraph()
        G.add_edge(0, 1, probability=0)
        G.add_edge(0, 2, probability=0.5)
        G.add_edge(2, 1, probability=0.5)
        G.add_edge(0, 3, probability=0)
        result = nx.most_likely_attack_paths(G, 0, [1, 3])
        assert result == {1: {"probability": 0.25, "path": [0, 2, 1]}}

    @pytest.mark.parametrize("p", [-0.1, 1.5])
    def test_invalid_probability(self, p):
        G = nx.DiGraph()
        G.add_edge(0, 1, probability=p)
        with pytest.raises(ValueError, match="not in"):
            nx.most_likely_attack_paths(G, 0, 1)

    @pytest.mark.parametrize("seed", range(10))
    def test_against_simple_paths(self, seed):
        G = random_attack_graph(seed)
        result = nx.most_likely_attack_paths(G, 0, [6, 7, 8])
        for t in (6, 7, 8):
            probs = [
                math.prod(G.edges[u, v]["probability"] for u, v in nx.utils.pairwise(p))
                for p in nx.all_simple_paths(G, 0, t)
            ]
            if not probs:
                assert t not in result
            else:
                assert result[t]["probability"] == pytest.approx(max(probs))


class TestChokePoints:
    def test_grid(self, grid_ot):
        assert nx.choke_points(grid_ot, "internet", "relay") == ["scada", "gateway"]
        assert nx.choke_points(grid_ot, "internet", "scada") == []
        # A second entry bypasses the control centre.
        assert nx.choke_points(grid_ot, ["internet", "contractor"], "relay") == []
        assert nx.choke_points(grid_ot, "contractor", "bay") == ["station hmi"]

    def test_target_is_entry(self, grid_ot):
        assert nx.choke_points(grid_ot, ["internet", "relay"], "relay") == []

    def test_single_entry_not_reported(self):
        G = nx.DiGraph([(0, 1), (1, 2)])
        assert nx.choke_points(G, 0, 2) == [1]
        assert nx.choke_points(G, [0, 1], 2) == []

    def test_unreachable(self, grid_ot):
        with pytest.raises(nx.NetworkXNoPath):
            nx.choke_points(grid_ot, "relay", "internet")

    @pytest.mark.parametrize("seed", range(15))
    def test_against_node_removal(self, seed):
        G = random_attack_graph(seed, n=10, p=0.25)
        entries, target = {0, 1}, 9
        if not reachable(G, entries, [target]):
            with pytest.raises(nx.NetworkXNoPath):
                nx.choke_points(G, entries, target)
            return
        expected = {
            v
            for v in set(G) - entries - {target}
            if not reachable(nx.restricted_view(G, [v], []), entries, [target])
        }
        result = nx.choke_points(G, entries, target)
        assert set(result) == expected
        # Ordered from the entries towards the target.
        for a, b in nx.utils.pairwise(result):
            assert nx.has_path(G, a, b)


def brute_force_cut(G, entries, targets, on):
    if on == "edges":
        elements = list(G.edges)
    else:
        elements = [v for v in G if v not in entries and v not in targets]
    best = math.inf
    for k in range(len(elements) + 1):
        for subset in itertools.combinations(elements, k):
            if on == "edges":
                cost = sum(G.edges[e]["hardening_cost"] for e in subset)
                H = nx.restricted_view(G, [], subset)
            else:
                cost = sum(G.nodes[v]["hardening_cost"] for v in subset)
                H = nx.restricted_view(G, subset, [])
            if cost < best and not reachable(H, entries, targets):
                best = cost
    return best


class TestDefenseCut:
    def test_edges(self, grid_ot):
        entries, targets = ["internet", "contractor"], ["relay", "bay"]
        cost, cut = nx.defense_cut(grid_ot, entries, targets)
        assert cost == brute_force_cut(grid_ot, entries, targets, "edges") == 6
        assert ("contractor", "station hmi") in cut
        H = nx.restricted_view(grid_ot, [], cut)
        assert not reachable(H, ["internet", "contractor"], ["relay", "bay"])

    def test_nodes(self, grid_ot):
        for v in grid_ot:
            grid_ot.nodes[v]["hardening_cost"] = 1
        cost, cut = nx.defense_cut(
            grid_ot, ["internet", "contractor"], ["relay", "bay"], on="nodes"
        )
        assert cost == 2
        assert "station hmi" in cut
        H = nx.restricted_view(grid_ot, cut, [])
        assert not reachable(H, ["internet", "contractor"], ["relay", "bay"])

    def test_default_capacity_counts_elements(self):
        G = nx.DiGraph([(0, 1), (0, 2), (1, 3), (2, 3), (3, 4)])
        assert nx.defense_cut(G, 0, 4) == (1, {(3, 4)})
        assert nx.defense_cut(G, 0, 4, on="nodes") == (1, {3})

    def test_undefendable_elements(self):
        G = nx.DiGraph()
        G.add_edge(0, 1, hardening_cost=math.inf)
        G.add_edge(1, 2, hardening_cost=5)
        assert nx.defense_cut(G, 0, 2) == (5, {(1, 2)})
        G.edges[1, 2]["hardening_cost"] = math.inf
        with pytest.raises(nx.NetworkXError, match="no finite-cost cut"):
            nx.defense_cut(G, 0, 2)

    def test_adjacent_entry_and_target(self):
        G = nx.DiGraph([(0, 1)])
        assert nx.defense_cut(G, 0, 1) == (1, {(0, 1)})
        with pytest.raises(nx.NetworkXError, match="no finite-cost cut"):
            nx.defense_cut(G, 0, 1, on="nodes")

    def test_already_separated(self):
        G = nx.DiGraph([(1, 0)])
        assert nx.defense_cut(G, 0, 1) == (0, set())

    def test_errors(self, grid_ot):
        with pytest.raises(nx.NetworkXError, match="also be a target"):
            nx.defense_cut(grid_ot, ["internet", "relay"], "relay")
        with pytest.raises(nx.NetworkXError, match="'edges' or 'nodes'"):
            nx.defense_cut(grid_ot, "internet", "relay", on="assets")

    @pytest.mark.parametrize("on", ["edges", "nodes"])
    @pytest.mark.parametrize("seed", range(12))
    def test_against_brute_force(self, seed, on):
        G = random_attack_graph(seed, n=7, p=0.3)
        entries, targets = {0}, {5, 6}
        expected = brute_force_cut(G, entries, targets, on)
        if expected == math.inf:
            with pytest.raises(nx.NetworkXError):
                nx.defense_cut(G, entries, targets, on=on)
            return
        cost, cut = nx.defense_cut(G, entries, targets, on=on)
        assert cost == expected
        if on == "edges":
            assert sum(G.edges[e]["hardening_cost"] for e in cut) == cost
            H = nx.restricted_view(G, [], cut)
        else:
            assert sum(G.nodes[v]["hardening_cost"] for v in cut) == cost
            assert not cut & (entries | targets)
            H = nx.restricted_view(G, cut, [])
        assert not reachable(H, entries, targets)


class TestBlastRadius:
    def test_grid(self, grid_ot):
        assert nx.blast_radius(grid_ot, "scada") == {"gateway": 1, "relay": 4, "bay": 3}
        assert nx.blast_radius(grid_ot, "scada", max_cost=3) == {"gateway": 1, "bay": 3}

    def test_several_compromised(self, grid_ot):
        result = nx.blast_radius(grid_ot, ["gateway", "station hmi"])
        assert result == {"relay": 3, "bay": 1}

    def test_weight_none_counts_hops(self, grid_ot):
        assert nx.blast_radius(grid_ot, "jump", weight=None) == {
            "scada": 1,
            "gateway": 2,
            "relay": 3,
            "bay": 3,
        }
