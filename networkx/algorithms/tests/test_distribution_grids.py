import pytest

import networkx as nx


@pytest.fixture
def small_grid():
    """Two feeders from substation "S" with one tie switch.

    S - 1 - 2 - 3
            |   :  (3, 5) is an open tie
            6   :
    S - 4 - 5 ..
    """
    G = nx.Graph(substation="S")
    G.add_edges_from([("S", 1), (1, 2), (2, 3), (2, 6), ("S", 4), (4, 5)])
    G.add_edge(3, 5, status="open")
    return G


def two_substation_grid(seed):
    """Two generated grids joined by tie switches between their feeder ends."""
    A = nx.random_distribution_feeder_graph(60, 3, n_ties=2, seed=seed)
    B = nx.random_distribution_feeder_graph(50, 2, n_ties=1, seed=seed + 1)
    B = nx.relabel_nodes(B, {v: v + 100 for v in B})
    G = nx.union(A, B)
    G.graph["substation"] = [0, 100]
    ends_a = [v for v in A if A.degree(v) == 1]
    ends_b = [v for v in B if B.degree(v) == 1]
    for a, b in zip(ends_a[:3], ends_b[:3]):
        G.add_edge(a, b, status="open", length=1.0)
    return G


def open_ties(G):
    return [(u, v) for u, v, s in G.edges(data="status") if s == "open"]


class TestSources:
    def test_from_graph_attribute(self, small_grid):
        assert nx.supply_path(small_grid, "S") == ["S"]

    def test_single_node_and_list(self, small_grid):
        assert nx.unsupplied_nodes(small_grid, sources="S") == set()
        H = nx.apply_switching(small_grid, to_open=[("S", 4)])
        assert nx.unsupplied_nodes(H, sources=[4]) == {"S", 1, 2, 3, 6}

    def test_missing_attribute(self):
        with pytest.raises(nx.NetworkXError, match="substation"):
            nx.is_radial(nx.path_graph(3))

    def test_empty(self):
        with pytest.raises(nx.NetworkXError, match="at least one source"):
            nx.is_radial(nx.path_graph(3), sources=[])

    @pytest.mark.parametrize("sources", [[0, 9], 9, None])
    def test_not_in_graph(self, sources):
        G = nx.path_graph(3)
        G.graph["substation"] = 9
        with pytest.raises(nx.NodeNotFound):
            nx.trace_feeders(G, sources=sources)


@pytest.mark.parametrize(
    "func",
    [
        nx.operating_graph,
        nx.is_radial,
        nx.unsupplied_nodes,
        nx.trace_feeders,
        nx.apply_switching,
        nx.section_contingencies,
    ],
)
@pytest.mark.parametrize("graph_type", [nx.DiGraph, nx.MultiGraph])
def test_not_implemented(func, graph_type):
    G = nx.path_graph(3, create_using=graph_type)
    with pytest.raises(nx.NetworkXNotImplemented):
        func(G)


@pytest.mark.parametrize("graph_type", [nx.DiGraph, nx.MultiGraph])
def test_supply_path_not_implemented(graph_type):
    G = nx.path_graph(3, create_using=graph_type)
    with pytest.raises(nx.NetworkXNotImplemented):
        nx.supply_path(G, 2, sources=0)


def test_operating_graph(small_grid):
    H = nx.operating_graph(small_grid)
    assert set(H) == set(small_grid)
    assert H.number_of_edges() == small_grid.number_of_edges() - 1
    assert not H.has_edge(3, 5)
    small_grid.edges[3, 5]["status"] = "closed"
    assert H.has_edge(3, 5)


def test_operating_graph_custom_attribute():
    G = nx.path_graph(3)
    G.edges[0, 1]["state"] = "open"
    assert sorted(nx.operating_graph(G, status="state").edges) == [(1, 2)]
    assert sorted(nx.operating_graph(G).edges) == [(0, 1), (1, 2)]


class TestIsRadial:
    @pytest.mark.parametrize("seed", range(5))
    def test_generated_grids(self, seed):
        G = nx.random_distribution_feeder_graph(80, 3, n_ties=3, seed=seed)
        assert nx.is_radial(G)
        H = nx.apply_switching(G, to_close=open_ties(G)[:1])
        assert not nx.is_radial(H)

    def test_two_sources(self):
        G = two_substation_grid(seed=1)
        assert nx.is_radial(G)
        H = nx.apply_switching(G, to_close=[open_ties(G)[-1]])
        assert not nx.is_radial(H)

    def test_unsupplied_island_is_allowed(self, small_grid):
        H = nx.apply_switching(small_grid, to_open=[(1, 2)])
        assert nx.is_radial(H)

    def test_loop_in_unsupplied_island(self):
        G = nx.path_graph(3)
        nx.add_cycle(G, [10, 11, 12])
        assert not nx.is_radial(G, sources=0)

    def test_meshed(self):
        assert not nx.is_radial(nx.cycle_graph(4), sources=0)


def test_unsupplied_nodes(small_grid):
    assert nx.unsupplied_nodes(small_grid) == set()
    H = nx.apply_switching(small_grid, to_open=[(1, 2)])
    assert nx.unsupplied_nodes(H) == {2, 3, 6}
    small_grid.add_node("isolated")
    assert nx.unsupplied_nodes(small_grid) == {"isolated"}


class TestTraceFeeders:
    @pytest.mark.parametrize("seed", range(3))
    def test_matches_generator_feeders(self, seed):
        G = nx.random_distribution_feeder_graph(120, 4, n_ties=4, seed=seed)
        heads = nx.trace_feeders(G)
        assert set(heads) == set(G) - {0}
        for bus, head in heads.items():
            assert G.has_edge(0, head)
            assert G.nodes[bus]["feeder"] == G.nodes[head]["feeder"]

    def test_two_sources(self):
        G = two_substation_grid(seed=2)
        heads = nx.trace_feeders(G)
        assert set(heads) == set(G) - {0, 100}
        for bus, head in heads.items():
            source = 0 if bus < 100 else 100
            assert G.has_edge(source, head)

    def test_after_transfer(self, small_grid):
        H = nx.apply_switching(small_grid, to_open=[(2, 3)], to_close=[(3, 5)])
        assert nx.trace_feeders(H)[3] == 4

    def test_unsupplied_excluded(self, small_grid):
        H = nx.apply_switching(small_grid, to_open=[("S", 4)])
        assert sorted(nx.trace_feeders(H)) == [1, 2, 3, 6]

    def test_meshed(self):
        G = nx.cycle_graph(5)
        assert nx.trace_feeders(G, sources=0) == {1: 1, 4: 4, 2: 1, 3: 4}


class TestSupplyPath:
    def test_paths_follow_tree(self):
        G = nx.random_distribution_feeder_graph(150, 3, n_ties=5, seed=3)
        T = nx.operating_graph(G)
        for v in G:
            path = nx.supply_path(G, v)
            assert path[0] == 0
            assert path[-1] == v
            assert path == nx.shortest_path(T, 0, v)

    def test_nearest_source(self):
        G = nx.path_graph(7)
        assert nx.supply_path(G, 4, sources=[0, 6]) == [6, 5, 4]

    def test_unsupplied(self, small_grid):
        H = nx.apply_switching(small_grid, to_open=[(1, 2)])
        with pytest.raises(nx.NetworkXNoPath):
            nx.supply_path(H, 3)

    def test_node_not_in_graph(self, small_grid):
        with pytest.raises(nx.NodeNotFound, match="node 99"):
            nx.supply_path(small_grid, 99)


class TestApplySwitching:
    def test_copy(self, small_grid):
        H = nx.apply_switching(small_grid, to_open=[(1, "S")], to_close=[(5, 3)])
        assert H.edges["S", 1]["status"] == "open"
        assert H.edges[3, 5]["status"] == "closed"
        assert "status" not in small_grid.edges["S", 1]
        assert small_grid.edges[3, 5]["status"] == "open"
        assert H.graph == small_grid.graph

    def test_custom_attribute(self):
        H = nx.apply_switching(nx.path_graph(3), to_open=[(0, 1)], status="state")
        assert H.edges[0, 1] == {"state": "open"}

    def test_missing_edge(self, small_grid):
        with pytest.raises(nx.NetworkXError, match="not in G"):
            nx.apply_switching(small_grid, to_close=[(1, 5)])

    def test_open_and_close(self, small_grid):
        with pytest.raises(nx.NetworkXError, match="both"):
            nx.apply_switching(small_grid, to_open=[(1, 2)], to_close=[(2, 1)])


def brute_force_contingencies(G):
    """Recompute section_contingencies by switching and re-tracing."""
    sources = G.graph["substation"]
    ties = open_ties(G)
    result = {}
    for u, v, s in G.edges(data="status"):
        if s == "open":
            continue
        H = nx.apply_switching(G, to_open=[(u, v)])
        lost = nx.unsupplied_nodes(H, sources)
        restored_by = []
        for tie in ties:
            K = nx.apply_switching(H, to_close=[tie])
            if not nx.unsupplied_nodes(K, sources):
                restored_by.append(frozenset(tie))
        result[frozenset((u, v))] = (lost, sorted(restored_by, key=sorted))
    return result


class TestSectionContingencies:
    def test_small_grid(self, small_grid):
        result = nx.section_contingencies(small_grid)
        assert list(result) == [("S", 1), ("S", 4), (1, 2), (4, 5), (2, 3), (2, 6)]
        # Feeder 1 is picked up by feeder 4 through the tie.
        assert result[("S", 1)] == {
            "interrupted": {1, 2, 3, 6},
            "restored_by": [(3, 5)],
        }
        assert result[("S", 4)] == {"interrupted": {4, 5}, "restored_by": [(3, 5)]}
        assert result[(2, 3)] == {"interrupted": {3}, "restored_by": [(3, 5)]}

    @pytest.mark.parametrize(
        "G",
        [
            nx.random_distribution_feeder_graph(60, 3, n_ties=4, seed=4),
            nx.random_distribution_feeder_graph(40, 1, n_ties=3, seed=5),
            nx.random_distribution_feeder_graph(
                50, 4, lateral_prob=0.7, n_ties=6, seed=6
            ),
            two_substation_grid(seed=7),
        ],
    )
    def test_against_brute_force(self, G):
        result = nx.section_contingencies(G)
        expected = brute_force_contingencies(G)
        assert {frozenset(s) for s in result} == set(expected)
        for (u, v), r in result.items():
            assert u == nx.supply_path(G, v)[-2]
            lost, restored_by = expected[frozenset((u, v))]
            assert r["interrupted"] == lost
            assert sorted(map(frozenset, r["restored_by"]), key=sorted) == restored_by

    def test_tie_to_ancestor(self):
        # A tie that bypasses two sections on the same branch.
        G = nx.path_graph(5)
        G.graph["substation"] = 0
        G.add_edge(1, 4, status="open")
        result = nx.section_contingencies(G)
        assert result[(1, 2)]["restored_by"] == [(1, 4)]
        assert result[(3, 4)]["restored_by"] == [(1, 4)]
        assert result[(0, 1)]["restored_by"] == []

    def test_tie_to_unsupplied_bus_ignored(self, small_grid):
        small_grid.add_edge(6, "island", status="open")
        result = nx.section_contingencies(small_grid)
        assert all((6, "island") not in r["restored_by"] for r in result.values())
        assert all("island" not in r["interrupted"] for r in result.values())

    def test_not_radial(self, small_grid):
        H = nx.apply_switching(small_grid, to_close=[(3, 5)])
        with pytest.raises(nx.NetworkXError, match="not radial"):
            nx.section_contingencies(H)
