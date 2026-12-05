import pytest

import networkx as nx


def closed_subgraph(G):
    return G.edge_subgraph(
        (u, v) for u, v, s in G.edges(data="status") if s == "closed"
    )


def open_edges(G):
    return [(u, v) for u, v, s in G.edges(data="status") if s == "open"]


@pytest.mark.parametrize(
    ("n", "n_feeders", "n_ties"), [(2, 1, 0), (10, 3, 0), (100, 4, 5), (500, 1, 10)]
)
def test_structure(n, n_feeders, n_ties):
    G = nx.random_distribution_feeder_graph(n, n_feeders, n_ties=n_ties, seed=1)
    assert sorted(G) == list(range(n))
    assert G.number_of_edges() == n - 1 + n_ties
    assert G.graph["substation"] == 0
    assert G.nodes[0]["type"] == "substation"
    assert "feeder" not in G.nodes[0]
    assert G.degree(0) == n_feeders
    assert nx.is_tree(closed_subgraph(G))
    assert len(open_edges(G)) == n_ties

    for v in range(1, n):
        assert G.nodes[v]["type"] == "bus"
        assert G.nodes[v]["feeder"] in range(n_feeders)
    # Each feeder is attached to the substation by exactly one section,
    # and every other closed section stays within one feeder.
    heads = {G.nodes[v]["feeder"] for v in G[0]}
    assert heads == set(range(n_feeders))
    for u, v in closed_subgraph(G).edges:
        if 0 not in (u, v):
            assert G.nodes[u]["feeder"] == G.nodes[v]["feeder"]
    for u, v, length in G.edges(data="length"):
        assert length > 0


@pytest.mark.parametrize(("max_degree", "n_ties"), [(2, 1), (3, 10), (5, 10)])
def test_max_degree(max_degree, n_ties):
    # Two path feeders (max_degree=2) have only one pair of ends.
    G = nx.random_distribution_feeder_graph(
        300, 2, lateral_prob=1, max_degree=max_degree, n_ties=n_ties, seed=2
    )
    T = closed_subgraph(G)
    assert max(d for v, d in T.degree if v != 0) <= max_degree
    if max_degree > 2:
        assert max(d for v, d in T.degree if v != 0) == max_degree


@pytest.mark.parametrize(
    "kwargs", [{"lateral_prob": 0}, {"lateral_prob": 0.7, "max_degree": 2}]
)
def test_feeders_are_paths(kwargs):
    n_feeders = 3
    G = nx.random_distribution_feeder_graph(60, n_feeders, seed=3, **kwargs)
    H = G.copy()
    H.remove_node(0)
    components = list(nx.connected_components(H))
    assert len(components) == n_feeders
    for nodes in components:
        path = H.subgraph(nodes)
        assert nx.is_tree(path)
        assert max(d for _, d in path.degree) <= 2


def test_lateral_prob_branches():
    G = nx.random_distribution_feeder_graph(200, 1, lateral_prob=0.5, seed=4)
    assert max(d for v, d in G.degree if v != 0) > 2


def test_ties_join_leaves_of_different_feeders():
    G = nx.random_distribution_feeder_graph(200, 5, n_ties=8, seed=5)
    T = closed_subgraph(G)
    for u, v in open_edges(G):
        assert T.degree(u) == T.degree(v) == 1
        assert G.nodes[u]["feeder"] != G.nodes[v]["feeder"]


def test_ties_single_feeder():
    G = nx.random_distribution_feeder_graph(100, 1, n_ties=3, seed=6)
    T = closed_subgraph(G)
    ties = open_edges(G)
    assert len(ties) == 3
    for u, v in ties:
        assert u != v
        assert T.degree(u) == T.degree(v) == 1


def test_all_tie_pairs_used():
    # A path feeder has a single leaf, so 4 path feeders give 6 pairs.
    G = nx.random_distribution_feeder_graph(41, 4, lateral_prob=0, n_ties=6, seed=7)
    ends = {v for v, d in closed_subgraph(G).degree if d == 1}
    assert len(ends) == 4
    assert {frozenset(e) for e in open_edges(G)} == {
        frozenset((u, v)) for u in ends for v in ends if u < v
    }


def test_too_many_ties():
    with pytest.raises(nx.NetworkXError, match="tie switches"):
        nx.random_distribution_feeder_graph(41, 4, lateral_prob=0, n_ties=7, seed=7)
    # A single path feeder has one end, so no tie can be placed.
    with pytest.raises(nx.NetworkXError, match="only 0 pairs"):
        nx.random_distribution_feeder_graph(10, 1, lateral_prob=0, n_ties=1)


def test_mean_length():
    G = nx.random_distribution_feeder_graph(20_000, 10, mean_length=0.4, seed=8)
    lengths = [length for _, _, length in G.edges(data="length")]
    assert sum(lengths) / len(lengths) == pytest.approx(0.4, rel=0.05)


def test_seed_reproducible():
    kwargs = {"n": 150, "n_feeders": 3, "n_ties": 4, "seed": 9}
    G1 = nx.random_distribution_feeder_graph(**kwargs)
    G2 = nx.random_distribution_feeder_graph(**kwargs)
    assert nx.utils.nodes_equal(G1.nodes(data=True), G2.nodes(data=True))
    assert nx.utils.edges_equal(G1.edges(data=True), G2.edges(data=True))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"n": 5, "n_feeders": 0},
        {"n": 3, "n_feeders": 3},
        {"n": 10, "lateral_prob": -0.1},
        {"n": 10, "lateral_prob": 1.5},
        {"n": 10, "max_degree": 1},
        {"n": 10, "n_ties": -1},
        {"n": 10, "mean_length": 0},
    ],
)
def test_invalid_parameters(kwargs):
    with pytest.raises(nx.NetworkXError):
        nx.random_distribution_feeder_graph(**kwargs)
