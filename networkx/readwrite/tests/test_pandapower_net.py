import pytest

import networkx as nx

pp = pytest.importorskip("pandapower")

CABLE = "NA2XS2Y 1x95 RM/25 12/20 kV"


def grid():
    """110 kV grid connection, one transformer, two 20 kV feeders.

    Bus 0 is the 110 kV bus, buses 1-6 are 20 kV. Lines: 0 (1-2), 1 (2-3),
    2 (1-4), 3 (4-5) and the tie 4 (3-5), held open by switch 0 at bus 3.
    Switch 1 is a closed bus-bus switch between buses 5 and 6.
    """
    net = pp.create_empty_network(name="test grid")
    hv = pp.create_bus(net, vn_kv=110, name="HV")
    for i in range(1, 7):
        pp.create_bus(net, vn_kv=20, name=f"MV{i}")
    pp.create_ext_grid(net, hv, name="Grid")
    pp.create_transformer(net, hv, 1, "25 MVA 110/20 kV", name="T1")
    for u, v in [(1, 2), (2, 3), (1, 4), (4, 5), (3, 5)]:
        pp.create_line(net, u, v, length_km=1.5, std_type=CABLE, name=f"L{u}{v}")
    pp.create_switch(net, 3, element=4, et="l", closed=False, type="LBS", name="tie")
    pp.create_switch(net, 5, element=6, et="b", closed=True, type="CB", name="coupler")
    pp.create_load(net, 3, p_mw=1.0, name="Load 3")
    pp.create_sgen(net, 5, p_mw=0.5, name="PV 5")
    pp.create_load(net, 6, p_mw=0.2, name="Load 6")
    return net


def section(contingencies, u, v):
    return next(r for s, r in contingencies.items() if set(s) == {u, v})


def test_nodes_and_graph_attributes():
    G = nx.from_pandapower(grid())
    assert type(G) is nx.Graph
    assert sorted(G) == list(range(7))
    assert G.graph == {"name": "test grid", "substation": [0]}
    assert G.nodes[0] == {
        "kind": "bus",
        "name": "HV",
        "vn_kv": 110.0,
        "in_service": True,
        "equipment": [
            {"kind": "ext_grid", "index": 0, "name": "Grid", "in_service": True}
        ],
    }
    assert G.nodes[2] == {
        "kind": "bus",
        "name": "MV2",
        "vn_kv": 20.0,
        "in_service": True,
    }
    assert [e["name"] for e in G.nodes[5]["equipment"]] == ["PV 5"]
    assert G.nodes[5]["equipment"][0]["kind"] == "sgen"


def test_branches():
    net = grid()
    G = nx.from_pandapower(net)
    assert G.number_of_edges() == 7
    trafo = G.edges[0, 1]
    assert trafo == {
        "kind": "trafo",
        "index": 0,
        "name": "T1",
        "sn_mva": 25.0,
        "vn_hv_kv": 110.0,
        "vn_lv_kv": 20.0,
        "in_service": True,
        "status": "closed",
    }
    line = G.edges[1, 2]
    assert line["kind"] == "line"
    assert line["index"] == 0
    assert line["status"] == "closed"
    assert line["length"] == 1.5
    assert line["parallel"] == 1
    r_per_km = net.line.at[0, "r_ohm_per_km"]
    assert line["r"] == pytest.approx(1.5 * r_per_km)
    assert "switches" not in line

    tie = G.edges[3, 5]
    assert (tie["index"], tie["status"], tie["switches"]) == (4, "open", [0])

    coupler = G.edges[5, 6]
    assert coupler == {
        "kind": "switch",
        "index": 1,
        "name": "coupler",
        "switch": True,
        "switch_type": "CB",
        "in_service": True,
        "status": "closed",
    }


def test_distribution_grid_analysis():
    G = nx.from_pandapower(grid())
    assert nx.is_radial(G)
    assert nx.unsupplied_nodes(G) == set()
    cont = nx.section_contingencies(G)
    # Every closed branch is a section: the transformer, four lines, the coupler.
    assert len(cont) == 6
    fault = section(cont, 2, 3)
    assert fault["interrupted"] == {3}
    assert [set(t) for t in fault["restored_by"]] == [{3, 5}]
    assert section(cont, 0, 1) == {"interrupted": set(range(1, 7)), "restored_by": []}
    assert section(cont, 5, 6)["interrupted"] == {6}

    # The feeders alone, fed from the transformer's low-voltage bus.
    mv = [n for n, kv in G.nodes(data="vn_kv") if kv < 50]
    H = G.subgraph(mv).copy()
    H.graph["substation"] = [1]
    assert nx.is_radial(H)
    assert section(nx.section_contingencies(H), 1, 4)["interrupted"] == {4, 5, 6}


def test_open_transformer_switch():
    net = grid()
    pp.create_switch(net, 1, element=0, et="t", closed=False)
    G = nx.from_pandapower(net)
    assert G.edges[0, 1]["status"] == "open"
    assert G.edges[0, 1]["switches"] == [2]
    assert nx.unsupplied_nodes(G) == set(range(1, 7))


def test_open_bus_bus_switch():
    net = grid()
    net.switch.at[1, "closed"] = False
    G = nx.from_pandapower(net)
    assert G.edges[5, 6]["status"] == "open"
    assert nx.unsupplied_nodes(G) == {6}


def test_out_of_service_branch():
    net = grid()
    net.line.at[2, "in_service"] = False  # line 1-4
    G = nx.from_pandapower(net)
    assert not G.has_edge(1, 4)
    assert nx.unsupplied_nodes(G) == {4, 5, 6}

    G = nx.from_pandapower(net, include_out_of_service=True)
    assert G.edges[1, 4]["in_service"] is False
    assert G.edges[1, 4]["status"] == "open"
    assert nx.unsupplied_nodes(G) == {4, 5, 6}


def test_out_of_service_bus():
    net = grid()
    net.bus.at[6, "in_service"] = False
    G = nx.from_pandapower(net)
    assert 6 not in G
    assert not G.has_edge(5, 6)

    G = nx.from_pandapower(net, include_out_of_service=True)
    assert G.nodes[6]["in_service"] is False
    # The switch itself is in service, but it cannot carry supply to a dead bus.
    assert G.edges[5, 6]["in_service"] is True
    assert G.edges[5, 6]["status"] == "open"
    assert nx.unsupplied_nodes(G) == {6}


def test_out_of_service_equipment():
    net = grid()
    net.load.at[0, "in_service"] = False
    assert "equipment" not in nx.from_pandapower(net).nodes[3]
    G = nx.from_pandapower(net, include_out_of_service=True)
    assert G.nodes[3]["equipment"] == [
        {"kind": "load", "index": 0, "name": "Load 3", "in_service": False}
    ]


def test_sources_need_an_external_grid_in_service():
    net = grid()
    net.ext_grid.at[0, "in_service"] = False
    assert "substation" not in nx.from_pandapower(net).graph
    net = grid()
    net.bus.at[0, "in_service"] = False
    G = nx.from_pandapower(net, include_out_of_service=True)
    assert "substation" not in G.graph


def test_parallel_branches():
    net = grid()
    pp.create_line(net, 1, 2, length_km=1.5, std_type=CABLE, name="L12b")
    with pytest.raises(nx.NetworkXError, match="multigraph=True"):
        nx.from_pandapower(net)

    G = nx.from_pandapower(net, multigraph=True)
    assert type(G) is nx.MultiGraph
    assert set(G[1][2]) == {("line", 0), ("line", 5)}
    assert G.edges[1, 2, ("line", 5)]["name"] == "L12b"
    assert G.edges[5, 6, ("switch", 1)]["switch"] is True


def test_out_of_service_parallel_branch_is_left_out():
    net = grid()
    pp.create_line(net, 1, 2, length_km=1.5, std_type=CABLE, in_service=False)
    assert nx.from_pandapower(net).number_of_edges() == 7


def test_three_winding_transformer():
    net = pp.create_empty_network()
    hv, mv, lv = (pp.create_bus(net, vn_kv=kv) for kv in (110, 20, 10))
    pp.create_ext_grid(net, hv)
    pp.create_transformer3w(net, hv, mv, lv, "63/25/38 MVA 110/20/10 kV", name="T3")
    pp.create_switch(net, lv, element=0, et="t3", closed=False)
    G = nx.from_pandapower(net)
    star = ("trafo3w", 0)
    assert G.nodes[star] == {"kind": "trafo3w", "name": "T3", "in_service": True}
    assert {G.edges[star, b]["side"] for b in (hv, mv, lv)} == {"hv", "mv", "lv"}
    assert G.edges[star, hv]["status"] == "closed"
    assert G.edges[star, lv]["status"] == "open"
    assert G.edges[star, lv]["switches"] == [0]
    assert "switches" not in G.edges[star, mv]
    assert nx.unsupplied_nodes(G) == {lv}


def dc_grid():
    """Two AC areas joined only by an HVDC link: VSC - DC line - VSC."""
    net = pp.create_empty_network()
    a0, a1, b0, b1 = (pp.create_bus(net, vn_kv=110) for _ in range(4))
    pp.create_ext_grid(net, a0)
    pp.create_line(net, a0, a1, length_km=10, std_type="149-AL1/24-ST1A 110.0")
    pp.create_line(net, b0, b1, length_km=10, std_type="149-AL1/24-ST1A 110.0")
    pp.create_load(net, b1, p_mw=10)
    d0, d1 = (pp.create_bus_dc(net, vn_kv=150) for _ in range(2))
    pp.create_vsc(net, a1, d0, r_ohm=0.1, x_ohm=1, r_dc_ohm=0.1, name="VSC A")
    pp.create_vsc(net, b0, d1, r_ohm=0.1, x_ohm=1, r_dc_ohm=0.1, name="VSC B")
    pp.create_line_dc(net, d0, d1, length_km=100, std_type="95-CU", name="Link")
    pp.create_source_dc(net, d0, name="DC source")
    return net


def test_dc_side():
    net = dc_grid()
    G = nx.from_pandapower(net)
    assert G.nodes["bus_dc", 0] == {
        "kind": "bus_dc",
        "dc": True,
        "vn_kv": 150.0,
        "in_service": True,
        "equipment": [
            {"kind": "source_dc", "index": 0, "name": "DC source", "in_service": True}
        ],
    }
    assert G.edges[1, ("bus_dc", 0)]["kind"] == "vsc"
    link = G.edges[("bus_dc", 0), ("bus_dc", 1)]
    assert (link["kind"], link["length"]) == ("line_dc", 100.0)
    assert link["r"] == pytest.approx(100 * net.line_dc.at[0, "r_ohm_per_km"])
    assert nx.number_connected_components(G) == 1
    assert nx.unsupplied_nodes(G) == set()


def test_include_dc_false():
    G = nx.from_pandapower(dc_grid(), include_dc=False)
    assert sorted(G) == [0, 1, 2, 3]
    assert nx.number_connected_components(G) == 2
    assert G.nodes[1]["equipment"] == [
        {"kind": "vsc", "index": 0, "name": "VSC A", "in_service": True}
    ]
    assert nx.unsupplied_nodes(G) == {2, 3}


def test_dcline():
    net = pp.create_empty_network()
    a, b = pp.create_bus(net, vn_kv=380), pp.create_bus(net, vn_kv=380)
    pp.create_dcline(
        net, a, b, p_mw=100, loss_percent=1, loss_mw=1, vm_from_pu=1, vm_to_pu=1
    )
    G = nx.from_pandapower(net)
    assert G.edges[a, b]["kind"] == "dcline"
    G = nx.from_pandapower(net, include_dc=False)
    assert G.number_of_edges() == 0
    assert G.nodes[a]["equipment"][0]["kind"] == "dcline"
    assert G.nodes[b]["equipment"][0]["kind"] == "dcline"


def test_converter_with_two_dc_buses():
    net = pp.create_empty_network()
    ac = pp.create_bus(net, vn_kv=110)
    plus, minus = (pp.create_bus_dc(net, vn_kv=150) for _ in range(2))
    pp.create_vsc_stacked(net, ac, plus, minus, r_ohm=0.1, x_ohm=1, r_dc_ohm=0.1)
    G = nx.from_pandapower(net)
    star = ("vsc_stacked", 0)
    assert G.nodes[star]["kind"] == "vsc_stacked"
    assert G.edges[star, ac]["side"] == "ac"
    assert G.edges[star, ("bus_dc", plus)]["side"] == "dc"
    assert G.edges[star, ("bus_dc", minus)]["side"] == "dc"


def test_geodata():
    net = pp.create_empty_network()
    pp.create_bus(net, vn_kv=20, geodata=(7.5, 48.1))
    pp.create_bus(net, vn_kv=20)
    G = nx.from_pandapower(net)
    assert G.nodes[0]["pos"] == (7.5, 48.1)
    assert "pos" not in G.nodes[1]


def test_empty_network():
    G = nx.from_pandapower(pp.create_empty_network())
    assert type(G) is nx.Graph
    assert len(G) == 0
    assert G.graph == {}


def test_plain_tables():
    """pandapower is not needed at conversion time: any mapping of tables works."""
    pd = pytest.importorskip("pandas")
    net = {
        "bus": pd.DataFrame({"vn_kv": [20.0, 20.0], "in_service": [True, True]}),
        "line": pd.DataFrame({"from_bus": [0], "to_bus": [1], "length_km": [2.0]}),
        "ext_grid": pd.DataFrame({"bus": [0]}),
    }
    G = nx.from_pandapower(net)
    assert G.graph["substation"] == [0]
    assert G.edges[0, 1]["length"] == 2.0
    assert G.edges[0, 1]["status"] == "closed"


# Loading the bundled MV Oberrhein network makes pandapower warn about its own
# data; that has nothing to do with the conversion.
@pytest.mark.filterwarnings("ignore:tap_dependency_table is missing:DeprecationWarning")
def test_mv_oberrhein_against_pandapower_topology():
    pn = pytest.importorskip("pandapower.networks")
    top = pytest.importorskip("pandapower.topology")
    net = pn.mv_oberrhein()
    sources = set(net.ext_grid.bus.tolist())

    def live_components():
        # pandapower's own graph of the live network leaves out open switches
        # and out-of-service elements. Copy it with plain int nodes and no
        # attributes: backends under test reject its numpy values.
        P = top.create_nxgraph(net)
        Q = nx.Graph()
        Q.add_nodes_from(int(n) for n in P)
        Q.add_edges_from((int(u), int(v)) for u, v in P.edges())
        return {frozenset(c) for c in nx.connected_components(Q)}

    def unsupplied():
        return set().union(*(c for c in live_components() if not c & sources))

    G = nx.from_pandapower(net)
    assert G.graph["substation"] == sorted(sources)
    ours = {frozenset(c) for c in nx.connected_components(nx.operating_graph(G))}
    assert ours == live_components()

    mv = [n for n, kv in G.nodes(data="vn_kv") if kv < 50]
    H = G.subgraph(mv).copy()
    H.graph["substation"] = sorted(net.trafo.lv_bus.tolist())
    assert nx.is_radial(H)
    base = unsupplied()
    for (u, v), result in nx.section_contingencies(H).items():
        line = H.edges[u, v]["index"]
        net.line.at[line, "in_service"] = False
        assert result["interrupted"] == unsupplied() - base
        net.line.at[line, "in_service"] = True
