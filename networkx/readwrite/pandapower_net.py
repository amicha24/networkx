"""
**********
pandapower
**********

Convert pandapower networks to graphs.

pandapower [1]_ is a Python tool for power system analysis. Its networks are
sets of pandas tables: buses, lines, transformers, switches, loads,
generators and more. :func:`from_pandapower` builds a graph from such a
network in which every branch carries a ``"status"`` attribute, the
convention used by :mod:`networkx.algorithms.distribution_grids`, so that
switching and restoration analysis can run on pandapower models.

pandapower has its own converter, ``pandapower.topology.create_nxgraph``.
That one leaves open lines and switches out of the graph, which suits
connectivity checks of the present state. :func:`from_pandapower` keeps them,
with ``status="open"``, so that a normally-open tie can be found and closed.

pandapower itself is not imported: the function reads the tables of the
network it is given.

References
----------
.. [1] L. Thurner et al., "pandapower - An Open-Source Python Tool for
   Convenient Modeling, Analysis, and Optimization of Electric Power
   Systems", IEEE Transactions on Power Systems, 33(6), 6510-6521, 2018.
   https://www.pandapower.org
"""

import json
from collections import defaultdict

import networkx as nx

__all__ = ["from_pandapower"]

# Elements with a single bus, listed in the "equipment" attribute of the bus.
_AC_EQUIPMENT = (
    "ext_grid",
    "gen",
    "sgen",
    "load",
    "storage",
    "shunt",
    "ward",
    "xward",
    "motor",
    "asymmetric_load",
    "asymmetric_sgen",
    "svc",
    "ssc",
)
_DC_EQUIPMENT = ("source_dc", "load_dc")

# Two-bus AC branches: table -> (from column, to column).
_AC_BRANCHES = {
    "line": ("from_bus", "to_bus"),
    "trafo": ("hv_bus", "lv_bus"),
    "impedance": ("from_bus", "to_bus"),
    "tcsc": ("from_bus", "to_bus"),
}


def _table(net, name):
    """Return the table `name` of `net`, or None if it is missing or empty."""
    df = net.get(name) if hasattr(net, "get") else getattr(net, name, None)
    if df is None or not hasattr(df, "columns") or len(df) == 0:
        return None
    return df


def _column(df, name, default=None):
    if name in df.columns:
        return df[name].tolist()
    return [default] * len(df)


def _missing(value):
    if value is None:
        return True
    try:
        return bool(value != value)  # NaN
    except TypeError:  # pandas.NA
        return True


def _clean(attrs):
    return {k: v for k, v in attrs.items() if not _missing(v)}


def _per_length(value, length, parallel):
    """Total of a per-km value over `length` km and `parallel` systems."""
    if _missing(value) or _missing(length):
        return None
    return value * length / (parallel or 1)


def _point(geo):
    """(x, y) of a GeoJSON point given as a string or a mapping, else None."""
    if _missing(geo):
        return None
    try:
        if isinstance(geo, str):
            geo = json.loads(geo)
        if geo.get("type") != "Point":
            return None
        x, y = geo["coordinates"][:2]
        return (float(x), float(y))
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


@nx._dispatchable(graphs=None, returns_graph=True)
def from_pandapower(
    net, *, multigraph=False, include_out_of_service=False, include_dc=True
):
    """Returns a graph of the buses and branches of a pandapower network.

    Parameters
    ----------
    net : pandapowerNet
        The network. Only its tables are read; pandapower does not need to
        be importable.
    multigraph : bool, optional (default=False)
        If False, return a :class:`~networkx.Graph` and raise an error when
        two branches join the same two nodes. If True, return a
        :class:`~networkx.MultiGraph` whose edges are keyed by
        ``(table, index)``, such as ``("line", 3)``.
    include_out_of_service : bool, optional (default=False)
        If False, buses and elements that are out of service are left out.
        If True, they are kept with ``in_service=False``, and every branch
        that is out of service or ends at a bus that is out of service is
        open.
    include_dc : bool, optional (default=True)
        If True, include DC buses (``bus_dc``), DC lines (``line_dc``),
        AC/DC converters (``vsc``, ``vsc_stacked``, ``vsc_bipolar``) and
        ``dcline`` links between AC buses. If False, only the AC network is
        built: converters and ``dcline`` links are listed in the
        ``"equipment"`` attribute of their AC buses instead.

    Returns
    -------
    G : Graph or MultiGraph
        AC buses are nodes labelled by their pandapower index. DC buses are
        nodes labelled ``("bus_dc", index)``. Elements with three buses
        (``trafo3w``) or with one AC and two DC buses (``vsc_stacked``,
        ``vsc_bipolar``) are nodes of their own, labelled
        ``(table, index)`` and joined to each of their buses.

        Nodes have the attributes, where known:

        - ``"kind"``: ``"bus"``, ``"bus_dc"`` or the table of a
          multi-bus element such as ``"trafo3w"``.
        - ``"name"``, ``"vn_kv"`` (nominal voltage in kV), ``"zone"`` and
          ``"in_service"``.
        - ``"dc"``: True for DC buses.
        - ``"pos"``: ``(x, y)`` from the bus geodata, when it is a point.
        - ``"equipment"``: list of dicts describing the single-bus elements
          at the bus (loads, generators, external grids, shunts, ...), each
          with ``"kind"`` (the table), ``"index"``, ``"name"`` and
          ``"in_service"``.

        Every edge has ``"kind"`` (the table), ``"index"``, ``"name"``,
        ``"in_service"`` and ``"status"``, which is ``"open"`` if the
        branch is cut by an open switch, and ``"closed"`` otherwise.
        Further attributes:

        - Bus-bus switches: ``"switch"`` (True) and ``"switch_type"``
          (``"CB"``, ``"LS"``, ``"LBS"`` or ``"DS"``).
        - Branches with switches at their ends: ``"switches"``, the
          indices of those switches in the ``switch`` table.
        - Lines and DC lines: ``"length"`` (km), ``"r"`` (ohm) and
          ``"parallel"``; lines also ``"x"`` (ohm).
        - Two-winding transformers: ``"sn_mva"``, ``"vn_hv_kv"`` and
          ``"vn_lv_kv"``.
        - Edges of three-winding transformers: ``"side"`` (``"hv"``,
          ``"mv"`` or ``"lv"``); edges of converters: ``"side"``
          (``"ac"`` or ``"dc"``).

        ``G.graph["substation"]`` lists the buses with an in-service
        external grid, if there are any, and ``G.graph["name"]`` holds the
        name of the network, if it has one.

    Raises
    ------
    NetworkXError
        If `multigraph` is False and two branches join the same two nodes.

    See Also
    --------
    networkx.algorithms.distribution_grids
    read_cgmes

    Notes
    -----
    A switch with ``et="b"`` is an edge between its two buses. A switch with
    ``et="l"`` or ``et="t"`` sits at one end of a line or transformer; the
    branch is open if any of its switches is open. A switch with
    ``et="t3"`` opens the side of a three-winding transformer at its bus.

    The functions in :mod:`networkx.algorithms.distribution_grids` take
    ``G.graph["substation"]`` as the default sources. For an external grid
    on the high-voltage side, the transformers are then branches like any
    other. To study the medium-voltage feeders on their own, take the
    subgraph of the medium-voltage buses and use the transformers'
    low-voltage buses as sources, as in the example below.

    Examples
    --------
    A 20 kV feeder pair with a normally-open tie between the feeder ends:

    >>> import pandapower as pp
    >>> net = pp.create_empty_network()
    >>> b = [pp.create_bus(net, vn_kv=20) for _ in range(5)]
    >>> _ = pp.create_ext_grid(net, b[0])
    >>> cable = "NA2XS2Y 1x95 RM/25 12/20 kV"
    >>> for u, v in [(0, 1), (1, 2), (0, 3), (3, 4), (2, 4)]:
    ...     _ = pp.create_line(net, b[u], b[v], length_km=1.0, std_type=cable)
    >>> _ = pp.create_switch(net, b[2], element=4, et="l", closed=False)
    >>> G = nx.from_pandapower(net)
    >>> G.graph["substation"]
    [0]
    >>> G.edges[2, 4]["status"], G.edges[2, 4]["switches"]
    ('open', [0])
    >>> nx.is_radial(G)
    True
    >>> nx.section_contingencies(G)[0, 1]
    {'interrupted': {1, 2}, 'restored_by': [(2, 4)]}

    The medium-voltage part of a network fed through transformers:

    >>> import pandapower.networks as pn  # doctest: +SKIP
    >>> net = pn.mv_oberrhein()  # doctest: +SKIP
    >>> G = nx.from_pandapower(net)  # doctest: +SKIP
    >>> mv = [n for n, kv in G.nodes(data="vn_kv") if kv and kv < 50]  # doctest: +SKIP
    >>> H = G.subgraph(mv).copy()  # doctest: +SKIP
    >>> H.graph["substation"] = sorted(net.trafo.lv_bus.tolist())  # doctest: +SKIP
    """
    G = nx.MultiGraph() if multigraph else nx.Graph()
    name = getattr(net, "name", None)
    if isinstance(name, str) and name:
        G.graph["name"] = name
    keep = include_out_of_service

    # Buses.
    for table, dc in (("bus", False), ("bus_dc", True)):
        if dc and not include_dc:
            continue
        df = _table(net, table)
        if df is None:
            continue
        rows = zip(
            df.index.tolist(),
            _column(df, "name"),
            _column(df, "vn_kv"),
            _column(df, "zone"),
            _column(df, "in_service", True),
            _column(df, "geo"),
        )
        for i, bus_name, vn_kv, zone, in_service, geo in rows:
            if not (in_service or keep):
                continue
            attrs = {"kind": table}
            if dc:
                attrs["dc"] = True
            attrs |= _clean({"name": bus_name, "vn_kv": vn_kv, "zone": zone})
            attrs["in_service"] = bool(in_service)
            pos = _point(geo)
            if pos is not None:
                attrs["pos"] = pos
            G.add_node((table, i) if dc else i, **attrs)

    def bus_in_service(node):
        return G.nodes[node].get("in_service", True)

    def add_branch(u, v, kind, index, attrs, *, in_service=True, closed=True):
        """Add a branch, or return without one if an end bus was left out."""
        if u not in G or v not in G:
            return
        live = in_service and bus_in_service(u) and bus_in_service(v)
        attrs = {
            "kind": kind,
            "index": index,
            **_clean(attrs),
            "in_service": bool(in_service),
            "status": "closed" if closed and live else "open",
        }
        if multigraph:
            G.add_edge(u, v, key=(kind, index), **attrs)
            return
        if G.has_edge(u, v):
            other = G.edges[u, v]
            raise nx.NetworkXError(
                f"{kind} {index} and {other['kind']} {other['index']} both join "
                f"{u!r} and {v!r}; use multigraph=True to keep both"
            )
        G.add_edge(u, v, **attrs)

    def add_equipment(node, kind, index, eq_name, in_service):
        if node not in G:
            return
        entry = {"kind": kind, "index": index}
        entry |= _clean({"name": eq_name})
        entry["in_service"] = bool(in_service)
        G.nodes[node].setdefault("equipment", []).append(entry)

    # Switches: bus-bus switches are edges; the others belong to a branch.
    branch_switches = defaultdict(list)  # (et, element) -> [(switch, bus, closed)]
    switch_edges = []
    df = _table(net, "switch")
    if df is not None:
        rows = zip(
            df.index.tolist(),
            _column(df, "bus"),
            _column(df, "element"),
            _column(df, "et"),
            _column(df, "closed", True),
            _column(df, "type"),
            _column(df, "name"),
        )
        for s, bus, element, et, closed, sw_type, sw_name in rows:
            if et == "b":
                switch_edges.append((s, bus, element, bool(closed), sw_type, sw_name))
            else:
                branch_switches[et, element].append((s, bus, bool(closed)))

    def switch_attrs(et, index):
        on_branch = branch_switches.get((et, index), [])
        attrs = {"switches": [s for s, _, _ in on_branch]} if on_branch else {}
        return attrs, all(closed for _, _, closed in on_branch)

    # Two-bus AC branches.
    for table, (from_col, to_col) in _AC_BRANCHES.items():
        df = _table(net, table)
        if df is None:
            continue
        cols = [df.index.tolist(), _column(df, from_col), _column(df, to_col)]
        cols += [_column(df, "name"), _column(df, "in_service", True)]
        if table == "line":
            extra = zip(
                _column(df, "length_km"),
                _column(df, "r_ohm_per_km"),
                _column(df, "x_ohm_per_km"),
                _column(df, "parallel", 1),
            )
        elif table == "trafo":
            extra = zip(
                _column(df, "sn_mva"), _column(df, "vn_hv_kv"), _column(df, "vn_lv_kv")
            )
        else:
            extra = ((),) * len(df)
        for (i, u, v, br_name, in_service), more in zip(zip(*cols), extra):
            if not (in_service or keep):
                continue
            attrs = {"name": br_name}
            closed = True
            if table == "line":
                length, r, x, parallel = more
                attrs |= {
                    "length": length,
                    "r": _per_length(r, length, parallel),
                    "x": _per_length(x, length, parallel),
                    "parallel": parallel,
                }
                sw, closed = switch_attrs("l", i)
                attrs |= sw
            elif table == "trafo":
                attrs |= dict(zip(("sn_mva", "vn_hv_kv", "vn_lv_kv"), more))
                sw, closed = switch_attrs("t", i)
                attrs |= sw
            add_branch(u, v, table, i, attrs, in_service=in_service, closed=closed)

    for s, u, v, closed, sw_type, sw_name in switch_edges:
        attrs = {"name": sw_name, "switch": True, "switch_type": sw_type}
        add_branch(u, v, "switch", s, attrs, closed=closed)

    # Three-winding transformers: a node joined to its three buses.
    df = _table(net, "trafo3w")
    if df is not None:
        rows = zip(
            df.index.tolist(),
            _column(df, "hv_bus"),
            _column(df, "mv_bus"),
            _column(df, "lv_bus"),
            _column(df, "name"),
            _column(df, "in_service", True),
        )
        for i, hv, mv, lv, t_name, in_service in rows:
            if not (in_service or keep):
                continue
            star = ("trafo3w", i)
            G.add_node(
                star,
                kind="trafo3w",
                **_clean({"name": t_name}),
                in_service=bool(in_service),
            )
            on_branch = branch_switches.get(("t3", i), [])
            for side, bus in (("hv", hv), ("mv", mv), ("lv", lv)):
                here = [(s, closed) for s, b, closed in on_branch if b == bus]
                attrs = {"name": t_name, "side": side}
                if here:
                    attrs["switches"] = [s for s, _ in here]
                closed = all(c for _, c in here)
                add_branch(
                    star, bus, "trafo3w", i, attrs, in_service=in_service, closed=closed
                )

    # DC side.
    links = [("dcline", "from_bus", "to_bus", False)]
    links += [("line_dc", "from_bus_dc", "to_bus_dc", True)]
    for table, from_col, to_col, both_dc in links:
        df = _table(net, table)
        if df is None:
            continue
        rows = zip(
            df.index.tolist(),
            _column(df, from_col),
            _column(df, to_col),
            _column(df, "name"),
            _column(df, "in_service", True),
            _column(df, "length_km"),
            _column(df, "r_ohm_per_km"),
            _column(df, "parallel", 1),
        )
        for i, u, v, br_name, in_service, length, r, parallel in rows:
            if not (in_service or keep):
                continue
            if not include_dc:
                if not both_dc:  # a dcline joins two AC buses
                    for bus in (u, v):
                        add_equipment(bus, table, i, br_name, in_service)
                continue
            attrs = {"name": br_name}
            if both_dc:
                attrs |= {"length": length, "r": _per_length(r, length, parallel)}
                attrs["parallel"] = parallel
                u, v = ("bus_dc", u), ("bus_dc", v)
            add_branch(u, v, table, i, attrs, in_service=in_service)

    converters = [("vsc", ("bus_dc",))]
    converters += [
        (t, ("bus_dc_plus", "bus_dc_minus")) for t in ("vsc_stacked", "vsc_bipolar")
    ]
    for table, dc_cols in converters:
        df = _table(net, table)
        if df is None:
            continue
        cols = [df.index.tolist(), _column(df, "bus")]
        cols += [_column(df, c) for c in dc_cols]
        cols += [_column(df, "name"), _column(df, "in_service", True)]
        for i, ac_bus, *dc_buses, conv_name, in_service in zip(*cols):
            if not (in_service or keep):
                continue
            if not include_dc:
                add_equipment(ac_bus, table, i, conv_name, in_service)
                continue
            dc_nodes = [("bus_dc", b) for b in dc_buses]
            if len(dc_nodes) == 1:
                attrs = {"name": conv_name}
                add_branch(ac_bus, dc_nodes[0], table, i, attrs, in_service=in_service)
                continue
            star = (table, i)
            G.add_node(
                star,
                kind=table,
                **_clean({"name": conv_name}),
                in_service=bool(in_service),
            )
            for side, bus in [("ac", ac_bus)] + [("dc", b) for b in dc_nodes]:
                attrs = {"name": conv_name, "side": side}
                add_branch(star, bus, table, i, attrs, in_service=in_service)

    # Single-bus elements.
    for tables, bus_col, dc in (
        (_AC_EQUIPMENT, "bus", False),
        (_DC_EQUIPMENT, "bus_dc", True),
    ):
        if dc and not include_dc:
            continue
        for table in tables:
            df = _table(net, table)
            if df is None:
                continue
            rows = zip(
                df.index.tolist(),
                _column(df, bus_col),
                _column(df, "name"),
                _column(df, "in_service", True),
            )
            for i, bus, eq_name, in_service in rows:
                if in_service or keep:
                    node = ("bus_dc", bus) if dc else bus
                    add_equipment(node, table, i, eq_name, in_service)

    sources = {
        bus
        for bus, eqs in G.nodes(data="equipment")
        if bus_in_service(bus)
        and any(e["kind"] == "ext_grid" and e["in_service"] for e in eqs or ())
    }
    if sources:
        G.graph["substation"] = sorted(sources)
    return G
