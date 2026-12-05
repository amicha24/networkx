"""Generators for random graphs resembling electrical distribution grids."""

import math

import networkx as nx
from networkx.utils import py_random_state

__all__ = ["random_distribution_feeder_graph"]


@py_random_state("seed")
@nx._dispatchable(graphs=None, returns_graph=True)
def random_distribution_feeder_graph(
    n,
    n_feeders=1,
    *,
    lateral_prob=0.3,
    max_degree=4,
    n_ties=0,
    mean_length=1.0,
    seed=None,
):
    """Returns a random graph resembling a radial distribution grid.

    Medium-voltage distribution grids are usually built as a meshed or
    looped network but operated radially: a substation feeds several
    feeders, each feeder is a tree, and a few normally-open tie switches
    join feeder ends so that load can be transferred after a fault. This
    generator produces graphs with that structure.

    Parameters
    ----------
    n : int
        Total number of nodes, including the substation. Must be at least
        ``n_feeders + 1``.
    n_feeders : int, optional (default=1)
        Number of feeders leaving the substation. Must be at least 1.
    lateral_prob : float, optional (default=0.3)
        Probability, in [0, 1], that a new bus starts a lateral branch
        rather than extending the branch that is currently growing. With
        ``lateral_prob=0`` every feeder is a path; larger values give
        bushier feeders.
    max_degree : int, optional (default=4)
        Maximum number of closed sections at any bus other than the
        substation, counting the section towards the substation. Must be at
        least 2. Tie switches are not counted.
    n_ties : int, optional (default=0)
        Number of normally-open tie switches to add between feeder ends.
    mean_length : float, optional (default=1.0)
        Mean of the section lengths stored in the ``"length"`` edge
        attribute. Must be positive. The unit is up to the caller.
    seed : integer, random_state, or None (default)
        Indicator of random number generation state.
        See :ref:`Randomness<randomness>`.

    Returns
    -------
    G : Graph
        An undirected graph with nodes ``0, ..., n - 1``. Node 0 is the
        substation; its label is also stored in ``G.graph["substation"]``.

        Node attributes:

        - ``"type"``: ``"substation"`` or ``"bus"``.
        - ``"feeder"``: index in ``range(n_feeders)`` of the feeder a bus
          belongs to. The substation has no ``"feeder"`` attribute.

        Edge attributes:

        - ``"length"``: positive float, the section length.
        - ``"status"``: ``"closed"`` for the line sections that make up the
          radial feeders, ``"open"`` for tie switches.

        The closed edges always form a spanning tree of `G`. With
        ``n_ties=k`` the graph has exactly ``n - 1 + k`` edges.

    Raises
    ------
    NetworkXError
        If a parameter is out of range, or if `n_ties` is larger than the
        number of available pairs of feeder ends.

    See Also
    --------
    random_labeled_tree
    random_internet_as_graph

    Notes
    -----
    The ``n - 1`` buses are first split among the feeders, each feeder
    receiving at least one bus and the rest assigned uniformly at random.
    Each feeder starts with one bus connected to the substation and then
    grows one bus at a time. The new bus is attached to the most recently
    added bus of the feeder with probability ``1 - lateral_prob``, and
    otherwise to a bus of the feeder chosen uniformly among those whose
    degree is below `max_degree`. This produces the long trunks with
    shorter laterals that are typical of medium-voltage feeders.

    Tie switches connect pairs of distinct leaf buses (feeder ends). When
    ``n_feeders > 1`` the two buses belong to different feeders; with a
    single feeder they close a loop within it. Pairs are chosen uniformly
    at random without repetition.

    Section lengths follow a log-normal distribution with mean
    `mean_length` and coefficient of variation 0.5.

    This is a simple topological model. It does not reproduce the hop
    distance or degree distributions fitted to real grids in [1]_, and it
    assigns no electrical parameters other than length.

    References
    ----------
    .. [1] Schweitzer, Eran, Anna Scaglione, Antonello Monti, and Giuliano
       Andrea Pagani. "Automated Generation Algorithm for Synthetic Medium
       Voltage Radial Distribution Systems." *IEEE Journal on Emerging and
       Selected Topics in Circuits and Systems* 7, no. 2 (2017): 271–284.
       https://doi.org/10.1109/JETCAS.2017.2682934

    Examples
    --------
    >>> G = nx.random_distribution_feeder_graph(30, 3, n_ties=2, seed=42)
    >>> G.number_of_nodes(), G.number_of_edges()
    (30, 31)
    >>> G.degree(G.graph["substation"])
    3

    The closed sections form the radial operating configuration:

    >>> closed = [(u, v) for u, v, s in G.edges(data="status") if s == "closed"]
    >>> nx.is_tree(G.edge_subgraph(closed))
    True

    Each tie switch joins the ends of two different feeders:

    >>> tie = next((u, v) for u, v, s in G.edges(data="status") if s == "open")
    >>> sorted(G.nodes[node]["feeder"] for node in tie)
    [0, 2]
    """
    if n_feeders < 1:
        raise nx.NetworkXError("n_feeders must be at least 1")
    if n < n_feeders + 1:
        raise nx.NetworkXError("n must be at least n_feeders + 1")
    if not 0 <= lateral_prob <= 1:
        raise nx.NetworkXError("lateral_prob must be in [0, 1]")
    if max_degree < 2:
        raise nx.NetworkXError("max_degree must be at least 2")
    if n_ties < 0:
        raise nx.NetworkXError("n_ties must be non-negative")
    if not mean_length > 0:
        raise nx.NetworkXError("mean_length must be positive")

    # Log-normal with the requested mean and a coefficient of variation of 0.5.
    sigma = math.sqrt(math.log(1.25))
    mu = math.log(mean_length) - sigma**2 / 2

    def section_length():
        return seed.lognormvariate(mu, sigma)

    substation = 0
    G = nx.Graph(substation=substation)
    G.add_node(substation, type="substation")

    sizes = [1] * n_feeders
    for _ in range(n - 1 - n_feeders):
        sizes[seed.randrange(n_feeders)] += 1

    new = 1
    for feeder, size in enumerate(sizes):
        G.add_node(new, type="bus", feeder=feeder)
        G.add_edge(substation, new, length=section_length(), status="closed")
        tip = new
        new += 1
        # Buses of this feeder that can still take another connection.
        # Kept as a list plus an index map so removal is O(1).
        available = [tip]
        position = {tip: 0}
        for _ in range(size - 1):
            if seed.random() < lateral_prob:
                parent = seed.choice(available)
            else:
                # The tip is always the newest bus, a leaf, so it has room.
                parent = tip
            G.add_node(new, type="bus", feeder=feeder)
            G.add_edge(parent, new, length=section_length(), status="closed")
            if G.degree(parent) >= max_degree:
                last = available.pop()
                if last != parent:
                    idx = position[parent]
                    available[idx] = last
                    position[last] = idx
                del position[parent]
            position[new] = len(available)
            available.append(new)
            tip = new
            new += 1

    if n_ties:
        for u, v in _sample_tie_pairs(G, n_feeders, n_ties, seed):
            G.add_edge(u, v, length=section_length(), status="open")

    return G


def _sample_tie_pairs(G, n_feeders, n_ties, seed):
    """Return `n_ties` distinct pairs of feeder ends to join with tie switches."""
    leaves = [v for v, d in G.degree if d == 1 and G.nodes[v]["type"] == "bus"]
    feeder = G.nodes.data("feeder")

    if n_feeders == 1:
        n_pairs = len(leaves) * (len(leaves) - 1) // 2
    else:
        per_feeder = {}
        for v in leaves:
            per_feeder[feeder[v]] = per_feeder.get(feeder[v], 0) + 1
        n_pairs = (len(leaves) ** 2 - sum(c * c for c in per_feeder.values())) // 2

    if n_ties > n_pairs:
        raise nx.NetworkXError(
            f"cannot place {n_ties} tie switches: only {n_pairs} pairs of "
            "feeder ends are available"
        )

    def valid(u, v):
        return u != v and (n_feeders == 1 or feeder[u] != feeder[v])

    if 2 * n_ties <= n_pairs:
        # Rejection sampling. A draw is a valid pair with probability
        # 2 * n_pairs / len(leaves)**2 and, since at most half the pairs are
        # ever taken, a new one with probability >= 1/2. The expected number
        # of draws is therefore at most len(leaves)**2, the same order as
        # enumerating all pairs below.
        chosen = {}
        while len(chosen) < n_ties:
            u, v = seed.choice(leaves), seed.choice(leaves)
            if valid(u, v):
                chosen.setdefault((min(u, v), max(u, v)), None)
        return list(chosen)

    pairs = [
        (u, v) for i, u in enumerate(leaves) for v in leaves[i + 1 :] if valid(u, v)
    ]
    return seed.sample(pairs, n_ties)
