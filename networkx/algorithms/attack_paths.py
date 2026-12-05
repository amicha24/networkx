"""Attack-path analysis on directed attack graphs.

An *attack graph* is a directed graph whose nodes are assets (hosts,
services, devices, accounts) and whose edges are attacker moves: an edge
``(u, v)`` means that an attacker who controls `u` can go on to compromise
`v`. Attack graphs of operational technology networks, such as substation
automation, SCADA, distributed energy resources and EV charging, are built
from the network architecture, the protocols in use and known weaknesses.

Edges may carry

- a **cost**: the attacker effort or time a move takes, added along a path;
- a **probability** in ``(0, 1]`` that the move succeeds, multiplied along a
  path, treating moves as independent;
- a **hardening cost**: what it costs a defender to remove the move, for
  example a firewall rule, multi-factor authentication or a patch.

Nodes may carry a hardening cost too, for defences that protect a whole
asset rather than a single move.

All functions take the sets of *entries* (where an attacker starts, such as
the Internet or a contractor laptop) and *targets* (assets whose compromise
matters, such as a protection relay) as a single node or an iterable of
nodes.
"""

import math

import networkx as nx
from networkx.utils import not_implemented_for

__all__ = [
    "blast_radius",
    "cheapest_attack_paths",
    "choke_points",
    "defense_cut",
    "most_likely_attack_paths",
]


def _node_set(G, nodes, what):
    if nodes in G:
        return {nodes}
    try:
        nodes = set(nodes)
    except TypeError:
        raise nx.NodeNotFound(f"{what} {nodes!r} is not in G") from None
    if not nodes:
        raise nx.NetworkXError(f"at least one {what} is required")
    for n in nodes:
        if n not in G:
            raise nx.NodeNotFound(f"{what} {n!r} is not in G")
    return nodes


@not_implemented_for("undirected")
@not_implemented_for("multigraph")
@nx._dispatchable(edge_attrs="weight")
def cheapest_attack_paths(G, entries, targets, weight="cost"):
    """Returns the lowest-cost attack path from any entry to each target.

    Parameters
    ----------
    G : NetworkX DiGraph
        The attack graph.
    entries : node or iterable of nodes
        Where the attacker starts.
    targets : node or iterable of nodes
        The assets to reach.
    weight : string or function, optional (default="cost")
        Edge attribute holding the non-negative cost of a move, or a function
        ``weight(u, v, data)`` as in :func:`dijkstra_path`. Edges without the
        attribute cost 1.

    Returns
    -------
    dict
        Maps each reachable target to a dict with ``"cost"``, the total cost,
        and ``"path"``, the list of nodes from an entry to the target.
        Unreachable targets are left out.

    Raises
    ------
    NodeNotFound
        If an entry or target is not in `G`.
    NetworkXError
        If `entries` or `targets` is empty.
    NetworkXNotImplemented
        If `G` is undirected or a multigraph.

    See Also
    --------
    most_likely_attack_paths
    multi_source_dijkstra

    Examples
    --------
    >>> G = nx.DiGraph()
    >>> G.add_edge("internet", "vpn", cost=4)
    >>> G.add_edge("internet", "laptop", cost=2)
    >>> G.add_edge("laptop", "vpn", cost=1)
    >>> G.add_edge("vpn", "scada", cost=3)
    >>> nx.cheapest_attack_paths(G, "internet", "scada")
    {'scada': {'cost': 6, 'path': ['internet', 'laptop', 'vpn', 'scada']}}
    """
    entries = _node_set(G, entries, "entry")
    targets = _node_set(G, targets, "target")
    dist, paths = nx.multi_source_dijkstra(G, entries, weight=weight)
    return {
        t: {"cost": dist[t], "path": paths[t]}
        for t in sorted(targets, key=str)
        if t in dist
    }


@not_implemented_for("undirected")
@not_implemented_for("multigraph")
@nx._dispatchable(edge_attrs={"probability": 1})
def most_likely_attack_paths(G, entries, targets, probability="probability"):
    """Returns the attack path most likely to succeed for each target.

    The success probability of a path is the product of the probabilities
    of its moves, which are taken as independent. The most likely path is a
    shortest path under the weights ``-log(p)``.

    Parameters
    ----------
    G : NetworkX DiGraph
        The attack graph.
    entries : node or iterable of nodes
        Where the attacker starts.
    targets : node or iterable of nodes
        The assets to reach.
    probability : string, optional (default="probability")
        Edge attribute holding the success probability of a move, in
        ``[0, 1]``. Edges without the attribute always succeed; edges with
        probability 0 are never used.

    Returns
    -------
    dict
        Maps each reachable target to a dict with ``"probability"``, the
        success probability of the best path, and ``"path"``, its nodes.
        Targets that cannot be reached with positive probability are left
        out.

    Raises
    ------
    ValueError
        If a probability is outside ``[0, 1]``.
    NodeNotFound
        If an entry or target is not in `G`.
    NetworkXError
        If `entries` or `targets` is empty.
    NetworkXNotImplemented
        If `G` is undirected or a multigraph.

    See Also
    --------
    cheapest_attack_paths

    Notes
    -----
    The probability of the single best path is a lower bound on the chance
    that the target is compromised, since an attacker may try several paths.

    Examples
    --------
    >>> G = nx.DiGraph()
    >>> G.add_edge("internet", "vpn", probability=0.2)
    >>> G.add_edge("internet", "laptop", probability=0.5)
    >>> G.add_edge("laptop", "vpn", probability=0.6)
    >>> G.add_edge("vpn", "scada", probability=0.5)
    >>> result = nx.most_likely_attack_paths(G, "internet", "scada")
    >>> result["scada"]["path"]
    ['internet', 'laptop', 'vpn', 'scada']
    >>> round(result["scada"]["probability"], 3)
    0.15
    """
    entries = _node_set(G, entries, "entry")
    targets = _node_set(G, targets, "target")

    def neg_log(u, v, d):
        p = d.get(probability, 1)
        if not 0 <= p <= 1:
            raise ValueError(f"probability of edge {(u, v)!r} is {p}, not in [0, 1]")
        return None if p == 0 else -math.log(p)

    dist, paths = nx.multi_source_dijkstra(G, entries, weight=neg_log)
    return {
        t: {"probability": math.exp(-dist[t]), "path": paths[t]}
        for t in sorted(targets, key=str)
        if t in dist
    }


@not_implemented_for("undirected")
@not_implemented_for("multigraph")
@nx._dispatchable
def choke_points(G, entries, target):
    """Returns the nodes that every attack path to `target` passes through.

    A choke point is an asset that lies on every path from every entry to
    the target. Protecting any single choke point cuts the target off.

    Parameters
    ----------
    G : NetworkX DiGraph
        The attack graph.
    entries : node or iterable of nodes
        Where the attacker starts.
    target : node
        The asset to protect.

    Returns
    -------
    list
        The choke points, ordered from the entry side towards the target.
        Entries and the target itself are not included.

    Raises
    ------
    NetworkXNoPath
        If `target` cannot be reached from any entry.
    NodeNotFound
        If an entry or the target is not in `G`.
    NetworkXError
        If `entries` is empty.
    NetworkXNotImplemented
        If `G` is undirected or a multigraph.

    See Also
    --------
    immediate_dominators
    defense_cut

    Notes
    -----
    The choke points are the dominators of `target` in the graph obtained by
    adding a virtual start node with an edge to every entry [1]_.

    References
    ----------
    .. [1] Cooper, Keith D., Timothy J. Harvey, and Ken Kennedy. "A Simple,
       Fast Dominance Algorithm." *Software Practice & Experience* 4 (2001).
       https://www.cs.tufts.edu/comp/150FP/archive/keith-cooper/dom14.pdf

    Examples
    --------
    >>> G = nx.DiGraph(
    ...     [
    ...         ("internet", "vpn"),
    ...         ("internet", "mail"),
    ...         ("mail", "workstation"),
    ...         ("vpn", "jump host"),
    ...         ("workstation", "jump host"),
    ...         ("jump host", "scada"),
    ...         ("scada", "relay"),
    ...     ]
    ... )
    >>> nx.choke_points(G, "internet", "relay")
    ['jump host', 'scada']
    """
    entries = _node_set(G, entries, "entry")
    if target not in G:
        raise nx.NodeNotFound(f"target {target!r} is not in G")
    if target in entries:
        return []
    start = object()
    H = nx.DiGraph(G.edges)
    H.add_nodes_from(G)
    H.add_edges_from((start, e) for e in entries)
    idom = nx.immediate_dominators(H, start)
    if target not in idom:
        raise nx.NetworkXNoPath(f"target {target!r} is not reachable from the entries")
    chain = []
    node = idom[target]
    while node is not start:
        chain.append(node)
        node = idom[node]
    return [n for n in reversed(chain) if n not in entries]


@not_implemented_for("undirected")
@not_implemented_for("multigraph")
@nx._dispatchable(preserve_all_attrs=True)
def defense_cut(G, entries, targets, capacity="hardening_cost", *, on="edges"):
    """Returns the cheapest set of defences that blocks every attack path.

    The defences are either attacker moves (edges) to remove or assets
    (nodes) to harden. The cheapest set is a minimum cut between the
    entries and the targets, found with a maximum flow.

    Parameters
    ----------
    G : NetworkX DiGraph
        The attack graph.
    entries : node or iterable of nodes
        Where the attacker starts.
    targets : node or iterable of nodes
        The assets to protect.
    capacity : string, optional (default="hardening_cost")
        Edge attribute (``on="edges"``) or node attribute (``on="nodes"``)
        holding the non-negative cost of the defence. Elements without the
        attribute cost 1, so by default the cut has as few elements as
        possible. Use ``float("inf")`` for elements that cannot be defended.
    on : ``"edges"`` or ``"nodes"``, optional (default="edges")
        Whether to cut moves or assets. Entries and targets are never cut.

    Returns
    -------
    cost : float
        Total cost of the defences.
    cut : set
        The edges ``(u, v)`` or nodes to defend. After removing them no
        target can be reached from any entry.

    Raises
    ------
    NetworkXError
        If an entry is also a target, if `on` is not ``"edges"`` or
        ``"nodes"``, or if no finite-cost cut exists (for example, an entry
        has a direct edge to a target and ``on="nodes"``).
    NodeNotFound
        If an entry or target is not in `G`.
    NetworkXNotImplemented
        If `G` is undirected or a multigraph.

    See Also
    --------
    choke_points
    minimum_cut

    Examples
    --------
    >>> G = nx.DiGraph()
    >>> G.add_edge("internet", "vpn", hardening_cost=2)  # MFA on the VPN
    >>> G.add_edge("internet", "mail", hardening_cost=5)  # mail filtering
    >>> G.add_edge("mail", "workstation", hardening_cost=3)  # EDR
    >>> G.add_edge("vpn", "scada", hardening_cost=4)
    >>> G.add_edge("workstation", "scada", hardening_cost=1)  # firewall rule
    >>> cost, cut = nx.defense_cut(G, "internet", "scada")
    >>> cost, sorted(cut)
    (3, [('internet', 'vpn'), ('workstation', 'scada')])

    Hardening assets instead of blocking moves:

    >>> G.nodes["vpn"]["hardening_cost"] = 3
    >>> G.nodes["workstation"]["hardening_cost"] = 2
    >>> G.nodes["mail"]["hardening_cost"] = 4
    >>> cost, cut = nx.defense_cut(G, "internet", "scada", on="nodes")
    >>> cost, sorted(cut)
    (5, ['vpn', 'workstation'])
    """
    if on not in ("edges", "nodes"):
        raise nx.NetworkXError(f"on must be 'edges' or 'nodes', not {on!r}")
    entries = _node_set(G, entries, "entry")
    targets = _node_set(G, targets, "target")
    if entries & targets:
        raise nx.NetworkXError("an entry cannot also be a target")

    source, sink = object(), object()
    F = nx.DiGraph()
    # Edges without a "capacity" attribute have infinite capacity.
    if on == "edges":
        F.add_edges_from((source, e) for e in entries)
        F.add_edges_from((t, sink) for t in targets)
        for u, v, d in G.edges(data=True):
            F.add_edge(u, v, capacity=d.get(capacity, 1))
    else:
        # Split each node into an "in" and an "out" copy joined by an edge
        # whose capacity is the cost of hardening the node.
        F.add_edges_from((source, (e, "in")) for e in entries)
        F.add_edges_from(((t, "out"), sink) for t in targets)
        for v, d in G.nodes(data=True):
            if v in entries or v in targets:
                F.add_edge((v, "in"), (v, "out"))
            else:
                F.add_edge((v, "in"), (v, "out"), capacity=d.get(capacity, 1))
        F.add_edges_from(((u, "out"), (v, "in")) for u, v in G.edges)

    try:
        cost, (reachable, _) = nx.minimum_cut(F, source, sink)
    except nx.NetworkXUnbounded:
        raise nx.NetworkXError(
            "no finite-cost cut separates the entries from the targets"
        ) from None
    if on == "edges":
        cut = {(u, v) for u, v in G.edges if u in reachable and v not in reachable}
    else:
        cut = {v for v in G if (v, "in") in reachable and (v, "out") not in reachable}
    return cost, cut


@not_implemented_for("undirected")
@not_implemented_for("multigraph")
@nx._dispatchable(edge_attrs="weight")
def blast_radius(G, compromised, weight="cost", max_cost=None):
    """Returns what an attacker can reach from already compromised assets.

    Parameters
    ----------
    G : NetworkX DiGraph
        The attack graph.
    compromised : node or iterable of nodes
        Assets the attacker already controls.
    weight : string or function, optional (default="cost")
        Edge attribute holding the cost of a move, as in
        :func:`cheapest_attack_paths`. Edges without it cost 1.
    max_cost : number, optional
        Only include assets reachable for at most this total cost.

    Returns
    -------
    dict
        Maps every further asset the attacker can reach to the lowest total
        cost of reaching it. The compromised assets are not included.

    Raises
    ------
    NodeNotFound
        If a compromised node is not in `G`.
    NetworkXError
        If `compromised` is empty.
    NetworkXNotImplemented
        If `G` is undirected or a multigraph.

    Examples
    --------
    >>> G = nx.DiGraph()
    >>> G.add_edge("csms", "charger 1", cost=1)
    >>> G.add_edge("csms", "charger 2", cost=1)
    >>> G.add_edge("charger 1", "home EMS", cost=4)
    >>> nx.blast_radius(G, "csms")
    {'charger 1': 1, 'charger 2': 1, 'home EMS': 5}
    >>> nx.blast_radius(G, "csms", max_cost=2)
    {'charger 1': 1, 'charger 2': 1}
    """
    compromised = _node_set(G, compromised, "compromised node")
    dist = nx.multi_source_dijkstra_path_length(
        G, compromised, cutoff=max_cost, weight=weight
    )
    return {v: c for v, c in dist.items() if v not in compromised}
