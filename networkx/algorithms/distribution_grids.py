"""Functions for analysing radially operated electrical distribution grids.

The grid is an undirected graph whose nodes are buses and whose edges are
line sections or switches. Supply enters at one or more *source* nodes,
typically substations.

Two conventions are shared by every function in this module:

- **Switch status.** An edge is *open* if its `status` attribute (by default
  ``"status"``) equals ``"open"``. Every other edge, including edges without
  the attribute, is *closed* and carries power. The closed edges form the
  *operating graph*.
- **Sources.** Functions take a `sources` argument: a single node or an
  iterable of nodes. If it is ``None``, the value of
  ``G.graph["substation"]`` is used, which is how
  :func:`~networkx.generators.distribution_grids.random_distribution_feeder_graph`
  marks its substation.

A grid is *radial* when its operating graph has no cycles and no two sources
are connected through closed edges. Buses that cannot be reached from any
source through closed edges are *unsupplied*.
"""

from collections import deque

import networkx as nx
from networkx.utils import not_implemented_for

__all__ = [
    "apply_switching",
    "is_radial",
    "operating_graph",
    "section_contingencies",
    "supply_path",
    "trace_feeders",
    "unsupplied_nodes",
]


def _sources(G, sources):
    """Return the list of source nodes, validating them against `G`."""
    if sources is None:
        if "substation" not in G.graph:
            raise nx.NetworkXError(
                "sources is None and G.graph has no 'substation' entry"
            )
        sources = G.graph["substation"]
    if sources in G:
        return [sources]
    try:
        sources = list(sources)
    except TypeError:
        raise nx.NodeNotFound(f"source {sources!r} is not in G") from None
    if not sources:
        raise nx.NetworkXError("at least one source is required")
    for s in sources:
        if s not in G:
            raise nx.NodeNotFound(f"source {s!r} is not in G")
    return sources


def _closed_neighbors(G, u, status):
    return (v for v, d in G._adj[u].items() if d.get(status) != "open")


def _supply_tree(G, sources, status):
    """Breadth-first search from all sources over closed edges.

    Returns a dict mapping each supplied node to its parent (``None`` for
    sources), in breadth-first order.
    """
    parent = dict.fromkeys(sources)
    queue = deque(sources)
    while queue:
        u = queue.popleft()
        for v in _closed_neighbors(G, u, status):
            if v not in parent:
                parent[v] = u
                queue.append(v)
    return parent


@not_implemented_for("directed")
@not_implemented_for("multigraph")
@nx._dispatchable(preserve_all_attrs=True, returns_graph=True)
def operating_graph(G, status="status"):
    """Returns a read-only view of `G` containing only its closed edges.

    Parameters
    ----------
    G : NetworkX Graph
        An undirected graph.
    status : string, optional (default="status")
        Edge attribute holding the switch status. Edges whose attribute
        equals ``"open"`` are left out of the view.

    Returns
    -------
    H : Graph view
        A view with every node of `G` and the closed edges of `G`.
        Changes to `G` are reflected in the view.

    Raises
    ------
    NetworkXNotImplemented
        If `G` is directed or a multigraph.

    See Also
    --------
    apply_switching
    networkx.classes.graphviews.subgraph_view

    Examples
    --------
    >>> G = nx.path_graph(4)
    >>> G.add_edge(3, 0, status="open")
    >>> H = nx.operating_graph(G)
    >>> sorted(H.edges)
    [(0, 1), (1, 2), (2, 3)]
    """

    def closed(u, v):
        return G._adj[u][v].get(status) != "open"

    return nx.subgraph_view(G, filter_edge=closed)


@not_implemented_for("directed")
@not_implemented_for("multigraph")
@nx._dispatchable(preserve_all_attrs=True)
def is_radial(G, sources=None, status="status"):
    """Returns True if the closed edges of `G` form a radial network.

    The network is radial when the operating graph (the closed edges) has no
    cycles and no two sources are connected through closed edges. Unsupplied
    buses do not make a network non-radial; use :func:`unsupplied_nodes` to
    find them.

    Parameters
    ----------
    G : NetworkX Graph
        An undirected graph.
    sources : node, iterable of nodes, or None (default)
        The supply points. If None, ``G.graph["substation"]`` is used.
    status : string, optional (default="status")
        Edge attribute holding the switch status; ``"open"`` means open.

    Returns
    -------
    bool

    Raises
    ------
    NetworkXError
        If `sources` is None and `G` has no ``"substation"`` graph attribute,
        or if `sources` is empty.
    NodeNotFound
        If a source is not in `G`.
    NetworkXNotImplemented
        If `G` is directed or a multigraph.

    Examples
    --------
    >>> G = nx.path_graph(4)
    >>> G.add_edge(3, 0, status="open")
    >>> nx.is_radial(G, sources=0)
    True
    >>> G.edges[3, 0]["status"] = "closed"
    >>> nx.is_radial(G, sources=0)
    False
    >>> G.edges[3, 0]["status"] = "open"
    >>> nx.is_radial(G, sources=[0, 3])
    False
    """
    sources = _sources(G, sources)
    H = operating_graph(G, status)
    if H.number_of_edges() >= H.number_of_nodes():
        return False
    src = set(sources)
    for component in nx.connected_components(H):
        sub = H.subgraph(component)
        if sub.number_of_edges() != len(component) - 1:
            return False
        if len(src.intersection(component)) > 1:
            return False
    return True


@not_implemented_for("directed")
@not_implemented_for("multigraph")
@nx._dispatchable(preserve_all_attrs=True)
def unsupplied_nodes(G, sources=None, status="status"):
    """Returns the nodes not connected to any source through closed edges.

    Parameters
    ----------
    G : NetworkX Graph
        An undirected graph.
    sources : node, iterable of nodes, or None (default)
        The supply points. If None, ``G.graph["substation"]`` is used.
    status : string, optional (default="status")
        Edge attribute holding the switch status; ``"open"`` means open.

    Returns
    -------
    set
        The unsupplied nodes.

    Raises
    ------
    NetworkXError
        If `sources` is None and `G` has no ``"substation"`` graph attribute,
        or if `sources` is empty.
    NodeNotFound
        If a source is not in `G`.
    NetworkXNotImplemented
        If `G` is directed or a multigraph.

    See Also
    --------
    apply_switching

    Examples
    --------
    Opening a section cuts off everything downstream of it:

    >>> G = nx.path_graph(5)
    >>> H = nx.apply_switching(G, to_open=[(1, 2)])
    >>> nx.unsupplied_nodes(H, sources=0)
    {2, 3, 4}
    """
    sources = _sources(G, sources)
    return set(G) - _supply_tree(G, sources, status).keys()


@not_implemented_for("directed")
@not_implemented_for("multigraph")
@nx._dispatchable(preserve_all_attrs=True)
def trace_feeders(G, sources=None, status="status"):
    """Returns the feeder each supplied bus belongs to.

    A feeder is identified by its *head*: the bus next to the source on the
    path that supplies it. Buses are traced through closed edges only.

    Parameters
    ----------
    G : NetworkX Graph
        An undirected graph.
    sources : node, iterable of nodes, or None (default)
        The supply points. If None, ``G.graph["substation"]`` is used.
    status : string, optional (default="status")
        Edge attribute holding the switch status; ``"open"`` means open.

    Returns
    -------
    dict
        Maps every supplied node other than the sources to the head of its
        feeder. Unsupplied nodes and sources are not included.

    Raises
    ------
    NetworkXError
        If `sources` is None and `G` has no ``"substation"`` graph attribute,
        or if `sources` is empty.
    NodeNotFound
        If a source is not in `G`.
    NetworkXNotImplemented
        If `G` is directed or a multigraph.

    Notes
    -----
    In a radial network every bus has a single supply path, so its feeder
    is well defined. If the network is not radial, buses are assigned along
    a breadth-first search tree grown from all sources at once, which is one
    of several possible assignments.

    Examples
    --------
    >>> G = nx.Graph(substation="S")
    >>> G.add_edges_from([("S", 1), (1, 2), (2, 3), ("S", 4), (4, 5)])
    >>> G.add_edge(3, 5, status="open")
    >>> feeders = nx.trace_feeders(G)
    >>> sorted(feeders.items())
    [(1, 1), (2, 1), (3, 1), (4, 4), (5, 4)]

    Grouping buses by feeder, for example to aggregate flexible loads:

    >>> groups = {}
    >>> for bus, head in feeders.items():
    ...     groups.setdefault(head, []).append(bus)
    >>> {head: sorted(buses) for head, buses in groups.items()}
    {1: [1, 2, 3], 4: [4, 5]}
    """
    sources = _sources(G, sources)
    parent = _supply_tree(G, sources, status)
    head = {}
    # Breadth-first order guarantees a parent is resolved before its children.
    for v, p in parent.items():
        if p is None:
            continue
        head[v] = v if parent[p] is None else head[p]
    return head


@not_implemented_for("directed")
@not_implemented_for("multigraph")
@nx._dispatchable(preserve_all_attrs=True)
def supply_path(G, node, sources=None, status="status"):
    """Returns the path of closed edges from a source to `node`.

    Parameters
    ----------
    G : NetworkX Graph
        An undirected graph.
    node : node
        The bus to trace.
    sources : node, iterable of nodes, or None (default)
        The supply points. If None, ``G.graph["substation"]`` is used.
    status : string, optional (default="status")
        Edge attribute holding the switch status; ``"open"`` means open.

    Returns
    -------
    list
        Nodes from the source to `node`, both included. If `node` is a
        source, the list contains only `node`.

    Raises
    ------
    NodeNotFound
        If `node` or a source is not in `G`.
    NetworkXNoPath
        If `node` is unsupplied.
    NetworkXError
        If `sources` is None and `G` has no ``"substation"`` graph attribute,
        or if `sources` is empty.
    NetworkXNotImplemented
        If `G` is directed or a multigraph.

    Notes
    -----
    In a radial network the path is unique. Otherwise this returns a path
    with the fewest edges to the nearest source.

    The search starts at `node` and stops at the first source reached, so it
    only explores the part of the grid between them.

    Examples
    --------
    The sections that must carry a load's power back to the substation:

    >>> G = nx.Graph(substation="S")
    >>> G.add_edges_from([("S", 1), (1, 2), (2, 3), ("S", 4), (4, 5)])
    >>> G.add_edge(3, 5, status="open")
    >>> nx.supply_path(G, 3)
    ['S', 1, 2, 3]
    """
    if node not in G:
        raise nx.NodeNotFound(f"node {node!r} is not in G")
    src = set(_sources(G, sources))
    pred = {node: None}
    queue = deque([node])
    while queue:
        u = queue.popleft()
        if u in src:
            path = []
            while u is not None:
                path.append(u)
                u = pred[u]
            return path
        for v in _closed_neighbors(G, u, status):
            if v not in pred:
                pred[v] = u
                queue.append(v)
    raise nx.NetworkXNoPath(f"node {node!r} is not supplied by any source")


@not_implemented_for("directed")
@not_implemented_for("multigraph")
@nx._dispatchable(preserve_all_attrs=True, returns_graph=True)
def apply_switching(G, to_open=(), to_close=(), status="status"):
    """Returns a copy of `G` with some edges opened or closed.

    Parameters
    ----------
    G : NetworkX Graph
        An undirected graph.
    to_open : iterable of edges, optional
        Edges to set to ``"open"``.
    to_close : iterable of edges, optional
        Edges to set to ``"closed"``.
    status : string, optional (default="status")
        Edge attribute holding the switch status.

    Returns
    -------
    H : Graph
        A copy of `G` with the new statuses. `G` is not modified.

    Raises
    ------
    NetworkXError
        If an edge is not in `G`, or appears in both `to_open` and
        `to_close`.
    NetworkXNotImplemented
        If `G` is directed or a multigraph.

    See Also
    --------
    operating_graph

    Examples
    --------
    Transfer bus 3 to the other feeder by closing the tie and opening the
    section that supplied it:

    >>> G = nx.Graph(substation="S")
    >>> G.add_edges_from([("S", 1), (1, 2), (2, 3), ("S", 4), (4, 5)])
    >>> G.add_edge(3, 5, status="open")
    >>> H = nx.apply_switching(G, to_open=[(2, 3)], to_close=[(3, 5)])
    >>> nx.supply_path(H, 3)
    ['S', 4, 5, 3]
    >>> nx.is_radial(H)
    True
    """
    to_open = [tuple(e) for e in to_open]
    to_close = [tuple(e) for e in to_close]
    for u, v in to_open + to_close:
        if not G.has_edge(u, v):
            raise nx.NetworkXError(f"edge {(u, v)!r} is not in G")
    both = {frozenset(e) for e in to_open} & {frozenset(e) for e in to_close}
    if both:
        edge = tuple(next(iter(both)))
        raise nx.NetworkXError(f"edge {edge!r} is in both to_open and to_close")
    H = G.copy()
    for u, v in to_open:
        H.edges[u, v][status] = "open"
    for u, v in to_close:
        H.edges[u, v][status] = "closed"
    return H


@not_implemented_for("directed")
@not_implemented_for("multigraph")
@nx._dispatchable(preserve_all_attrs=True)
def section_contingencies(G, sources=None, status="status"):
    """Returns the effect of losing each closed section of a radial grid.

    For every closed section, this reports the buses that lose supply when
    the section fails (the *interrupted* buses) and the open tie switches
    that can each restore supply to all of them once the faulted section
    is isolated.

    Parameters
    ----------
    G : NetworkX Graph
        An undirected graph whose operating graph is radial.
    sources : node, iterable of nodes, or None (default)
        The supply points. If None, ``G.graph["substation"]`` is used.
    status : string, optional (default="status")
        Edge attribute holding the switch status; ``"open"`` means open.

    Returns
    -------
    dict
        Keyed by section ``(u, v)``, oriented so that `u` is on the source
        side. Each value is a dict with:

        - ``"interrupted"``: set of buses downstream of the section, which
          lose supply when it fails.
        - ``"restored_by"``: list of open edges, each of which restores
          supply to every interrupted bus when closed. Empty if the
          interruption cannot be restored by closing a single tie switch.

        Only sections between supplied buses are included, in breadth-first
        order from the sources.

    Raises
    ------
    NetworkXError
        If the operating graph is not radial, if `sources` is None and `G`
        has no ``"substation"`` graph attribute, or if `sources` is empty.
    NodeNotFound
        If a source is not in `G`.
    NetworkXNotImplemented
        If `G` is directed or a multigraph.

    See Also
    --------
    is_radial

    Notes
    -----
    After a fault on section ``(u, v)`` is isolated, the interrupted buses
    are the subtree below `v`, which stays connected through its own closed
    sections. A tie switch restores them if exactly one of its ends lies in
    that subtree and the other end is still supplied. Equivalently, the
    section lies on the path of closed edges that the tie would close into a
    loop, or, for a tie between two separately supplied trees, on the path
    from either end to its source.

    Only topology is considered: thermal limits, voltage drop and protection
    settings may prevent a restoration that is possible here.

    Let `d` be the depth of the deepest bus. The function runs in
    ``O(n * d + t * d)`` time for `n` buses and `t` tie switches.

    Examples
    --------
    >>> G = nx.Graph(substation="S")
    >>> G.add_edges_from([("S", 1), (1, 2), (2, 3), (2, 6), ("S", 4), (4, 5)])
    >>> G.add_edge(3, 5, status="open")
    >>> result = nx.section_contingencies(G)
    >>> sorted(result[(1, 2)]["interrupted"])
    [2, 3, 6]
    >>> result[(1, 2)]["restored_by"]
    [(3, 5)]

    The tie does not help when the lateral to bus 6 fails:

    >>> result[(2, 6)]["restored_by"]
    []

    Sections whose loss no single tie switch can restore:

    >>> exposed = [s for s, r in result.items() if not r["restored_by"]]
    >>> exposed
    [(2, 6)]
    """
    sources = _sources(G, sources)
    if not is_radial(G, sources, status):
        raise nx.NetworkXError("the operating graph of G is not radial")
    parent = _supply_tree(G, sources, status)

    depth = {}
    for v, p in parent.items():
        depth[v] = 0 if p is None else depth[p] + 1

    downstream = {v: {v} for v in parent}
    for v in reversed(parent):
        p = parent[v]
        if p is not None:
            downstream[p] |= downstream[v]

    result = {
        (p, v): {"interrupted": downstream[v], "restored_by": []}
        for v, p in parent.items()
        if p is not None
    }

    for a, b, s in G.edges(data=status):
        if s != "open" or a not in parent or b not in parent:
            continue
        x, y = a, b
        while x != y:
            if depth[x] < depth[y]:
                x, y = y, x
            if parent[x] is None:
                # Both ends reached the sources of two different trees.
                break
            result[(parent[x], x)]["restored_by"].append((a, b))
            x = parent[x]
    return result
