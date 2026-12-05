import io
import zipfile

import pytest

import networkx as nx

# A small node-breaker model. Each object is (class, id, properties); a
# property value given as ("ref", id) is an rdf:resource reference.
R = "ref"

EQ = [
    ("Substation", "SUB1", {"IdentifiedObject.name": "North"}),
    ("Substation", "SUB2", {"IdentifiedObject.name": "South"}),
    ("BaseVoltage", "BV110", {"BaseVoltage.nominalVoltage": "110"}),
    ("BaseVoltage", "BV20", {"BaseVoltage.nominalVoltage": "20"}),
    ("BaseVoltage", "BV10", {"BaseVoltage.nominalVoltage": "10"}),
    (
        "VoltageLevel",
        "VL1",
        {
            "IdentifiedObject.name": "North 110",
            "VoltageLevel.Substation": (R, "SUB1"),
            "VoltageLevel.BaseVoltage": (R, "BV110"),
        },
    ),
    (
        "VoltageLevel",
        "VL2",
        {
            "IdentifiedObject.name": "North 20",
            "VoltageLevel.Substation": (R, "SUB1"),
            "VoltageLevel.BaseVoltage": (R, "BV20"),
        },
    ),
    (
        "VoltageLevel",
        "VL3",
        {
            "IdentifiedObject.name": "North 10",
            "VoltageLevel.Substation": (R, "SUB1"),
            "VoltageLevel.BaseVoltage": (R, "BV10"),
        },
    ),
    (
        "VoltageLevel",
        "VL4",
        {
            "IdentifiedObject.name": "South 110",
            "VoltageLevel.Substation": (R, "SUB2"),
            "VoltageLevel.BaseVoltage": (R, "BV110"),
        },
    ),
    ("Bay", "BAY1", {"Bay.VoltageLevel": (R, "VL1")}),
    (
        "ConnectivityNode",
        "CN1",
        {
            "IdentifiedObject.name": "busbar",
            "ConnectivityNode.ConnectivityNodeContainer": (R, "VL1"),
        },
    ),
    (
        "ConnectivityNode",
        "CN2",
        {
            "IdentifiedObject.name": "line bay",
            "ConnectivityNode.ConnectivityNodeContainer": (R, "BAY1"),
        },
    ),
    (
        "ConnectivityNode",
        "CN3",
        {"ConnectivityNode.ConnectivityNodeContainer": (R, "VL2")},
    ),
    (
        "ConnectivityNode",
        "CN4",
        {"ConnectivityNode.ConnectivityNodeContainer": (R, "VL2")},
    ),
    (
        "ConnectivityNode",
        "CN5",
        {"ConnectivityNode.ConnectivityNodeContainer": (R, "VL3")},
    ),
    (
        "ConnectivityNode",
        "CN6",
        {"ConnectivityNode.ConnectivityNodeContainer": (R, "VL4")},
    ),
    ("BusbarSection", "BBS1", {"IdentifiedObject.name": "BB North"}),
    (
        "Breaker",
        "BRK1",
        {"IdentifiedObject.name": "Line breaker", "Switch.normalOpen": "false"},
    ),
    ("Disconnector", "DIS1", {"Switch.normalOpen": "true"}),
    ("Disconnector", "DIS2", {"Switch.normalOpen": "false"}),
    (
        "ACLineSegment",
        "LINE1",
        {
            "IdentifiedObject.name": "North-South 1",
            "ACLineSegment.r": "1.5",
            "ACLineSegment.x": "4.0",
            "Conductor.length": "12.5",
            "ConductingEquipment.BaseVoltage": (R, "BV110"),
        },
    ),
    ("ACLineSegment", "LINE2", {"IdentifiedObject.name": "North-South 2"}),
    ("PowerTransformer", "TR2", {"IdentifiedObject.name": "T2"}),
    (
        "PowerTransformerEnd",
        "TR2E1",
        {
            "PowerTransformerEnd.PowerTransformer": (R, "TR2"),
            "TransformerEnd.Terminal": (R, "T_TR2_1"),
            "PowerTransformerEnd.ratedU": "110",
            "PowerTransformerEnd.r": "0.5",
            "PowerTransformerEnd.x": "12",
        },
    ),
    (
        "PowerTransformerEnd",
        "TR2E2",
        {
            "PowerTransformerEnd.PowerTransformer": (R, "TR2"),
            "TransformerEnd.Terminal": (R, "T_TR2_2"),
            "PowerTransformerEnd.ratedU": "20",
            "PowerTransformerEnd.r": "0",
            "PowerTransformerEnd.x": "0",
        },
    ),
    ("PowerTransformer", "TR3", {"IdentifiedObject.name": "T3"}),
    (
        "PowerTransformerEnd",
        "TR3E1",
        {
            "TransformerEnd.Terminal": (R, "T_TR3_1"),
            "PowerTransformerEnd.ratedU": "110",
        },
    ),
    ("EnergyConsumer", "LOAD1", {"IdentifiedObject.name": "Town"}),
    ("SynchronousMachine", "GEN1", {"IdentifiedObject.name": "Plant"}),
]

TERMINALS = [
    # (terminal id, equipment, sequence number, connectivity node)
    ("T_BBS1", "BBS1", 1, "CN1"),
    ("T_BRK1_1", "BRK1", 1, "CN1"),
    ("T_BRK1_2", "BRK1", 2, "CN2"),
    ("T_DIS1_1", "DIS1", 1, "CN3"),
    ("T_DIS1_2", "DIS1", 2, "CN4"),
    ("T_DIS2_1", "DIS2", 1, "CN4"),
    ("T_DIS2_2", "DIS2", 2, "CN3"),
    ("T_LINE1_1", "LINE1", 1, "CN2"),
    ("T_LINE1_2", "LINE1", 2, "CN6"),
    ("T_LINE2_1", "LINE2", 1, "CN2"),
    ("T_LINE2_2", "LINE2", 2, "CN6"),
    ("T_TR2_2", "TR2", 2, "CN3"),
    ("T_TR2_1", "TR2", 1, "CN1"),
    ("T_TR3_1", "TR3", 1, "CN1"),
    ("T_TR3_2", "TR3", 2, "CN3"),
    ("T_TR3_3", "TR3", 3, "CN5"),
    ("T_LOAD1", "LOAD1", 1, "CN4"),
    ("T_GEN1", "GEN1", 1, "CN6"),
    ("T_LOOSE", "GEN1", 2, None),  # a terminal without a node is ignored
]

SSH = [
    ("Breaker", "BRK1", {"Switch.open": "true"}),
    ("Terminal", "T_LOAD1", {"ACDCTerminal.connected": "false"}),
    ("Terminal", "T_LINE2_2", {"ACDCTerminal.connected": "false"}),
]


def eq_objects(with_nodes=True):
    objects = list(EQ)
    for tid, equipment, seq, node in TERMINALS:
        props = {
            "Terminal.ConductingEquipment": (R, equipment),
            "ACDCTerminal.sequenceNumber": str(seq),
        }
        if with_nodes and node is not None:
            props["Terminal.ConnectivityNode"] = (R, node)
        objects.append(("Terminal", tid, props))
    return objects


def document(objects, style="2.4"):
    """Serialize objects as CIM RDF/XML in CGMES 2.4 or 3.0 style."""
    cim = "http://iec.ch/TC57/2013/CIM-schema-cim16#"
    if style == "3.0":
        cim = "http://iec.ch/TC57/CIM100#"
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"'
            f' xmlns:cim="{cim}"'
            ' xmlns:md="http://iec.ch/TC57/61970-552/ModelDescription/1#">'
        ),
        (
            '<md:FullModel rdf:about="urn:uuid:model">'
            "<md:Model.profile>test</md:Model.profile></md:FullModel>"
        ),
    ]
    for cls, ident, props in objects:
        if style == "3.0":
            head = f'<cim:{cls} rdf:about="urn:uuid:{ident}">'
        else:
            head = f'<cim:{cls} rdf:ID="_{ident}">'
        body = []
        for key, value in props.items():
            if isinstance(value, tuple):
                body.append(f'<cim:{key} rdf:resource="#_{value[1]}"/>')
            else:
                body.append(f"<cim:{key}>{value}</cim:{key}>")
        lines.append(head + "".join(body) + f"</cim:{cls}>")
    lines.append("</rdf:RDF>")
    return "\n".join(lines).encode()


def ssh_document(objects):
    """Serialize SSH objects with rdf:about references to EQ objects."""
    lines = [
        (
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"'
            ' xmlns:cim="http://iec.ch/TC57/2013/CIM-schema-cim16#">'
        )
    ]
    for cls, ident, props in objects:
        body = "".join(f"<cim:{k}>{v}</cim:{k}>" for k, v in props.items())
        lines.append(f'<cim:{cls} rdf:about="#_{ident}">{body}</cim:{cls}>')
    lines.append("</rdf:RDF>")
    return "\n".join(lines).encode()


@pytest.fixture
def model():
    return nx.read_cgmes(
        io.BytesIO(document(eq_objects())), io.BytesIO(ssh_document(SSH))
    )


def test_nodes(model):
    assert set(model) == {"CN1", "CN2", "CN3", "CN4", "CN5", "CN6", "TR3"}
    assert model.nodes["CN1"] == {
        "kind": "ConnectivityNode",
        "name": "busbar",
        "voltage_level": "North 110",
        "substation": "North",
        "nominal_voltage": 110.0,
        "equipment": [
            {
                "mrid": "BBS1",
                "kind": "BusbarSection",
                "name": "BB North",
                "connected": True,
            }
        ],
    }
    # A node inside a bay inherits the bay's voltage level.
    assert model.nodes["CN2"]["voltage_level"] == "North 110"
    assert model.nodes["CN6"]["substation"] == "South"
    assert model.nodes["CN5"]["nominal_voltage"] == 10.0
    assert model.nodes["TR3"] == {"kind": "PowerTransformer", "name": "T3"}


def test_single_terminal_equipment(model):
    (load,) = model.nodes["CN4"]["equipment"]
    assert load == {
        "mrid": "LOAD1",
        "kind": "EnergyConsumer",
        "name": "Town",
        "connected": False,
    }
    (gen,) = model.nodes["CN6"]["equipment"]
    assert gen["kind"] == "SynchronousMachine"
    assert gen["connected"] is True


def test_switches(model):
    brk = model.edges["CN1", "CN2", "BRK1"]
    assert brk == {
        "kind": "Breaker",
        "name": "Line breaker",
        "switch": True,
        "normal_open": False,
        "status": "open",
    }
    assert model.edges["CN3", "CN4", "DIS1"]["status"] == "open"
    assert model.edges["CN3", "CN4", "DIS2"]["status"] == "closed"


def test_lines(model):
    assert model.number_of_edges("CN2", "CN6") == 2
    assert model.edges["CN2", "CN6", "LINE1"] == {
        "kind": "ACLineSegment",
        "name": "North-South 1",
        "r": 1.5,
        "x": 4.0,
        "length": 12.5,
        "nominal_voltage": 110.0,
        "status": "closed",
    }
    # A disconnected terminal opens the line.
    assert model.edges["CN2", "CN6", "LINE2"]["status"] == "open"


def test_transformers(model):
    t2 = model.edges["CN1", "CN3", "TR2"]
    assert t2["rated_u"] == (110.0, 20.0)
    assert t2["r"] == 0.5
    assert t2["x"] == 12.0
    assert t2["status"] == "closed"
    assert sorted(model["TR3"]) == ["CN1", "CN3", "CN5"]
    assert model.edges["TR3", "CN1", "TR3"]["rated_u"] == 110.0
    assert "rated_u" not in model.edges["TR3", "CN5", "TR3"]


def test_without_ssh_uses_normal_state():
    G = nx.read_cgmes(io.BytesIO(document(eq_objects())))
    assert G.edges["CN1", "CN2", "BRK1"]["status"] == "closed"
    assert G.edges["CN3", "CN4", "DIS1"]["status"] == "open"
    assert G.nodes["CN4"]["equipment"][0]["connected"] is True


def test_cgmes3_identifiers(model):
    G = nx.read_cgmes(
        io.BytesIO(document(eq_objects(), style="3.0")),
        io.BytesIO(ssh_document(SSH)),
    )
    assert nx.utils.nodes_equal(G.nodes(data=True), model.nodes(data=True))
    assert nx.utils.edges_equal(
        G.edges(keys=True, data=True), model.edges(keys=True, data=True)
    )


def test_bus_branch_from_topology_profile():
    tp = [
        (
            "TopologicalNode",
            "TN1",
            {
                "IdentifiedObject.name": "North bus",
                "TopologicalNode.ConnectivityNodeContainer": (R, "VL1"),
            },
        ),
        ("TopologicalNode", "TN2", {"TopologicalNode.BaseVoltage": (R, "BV110")}),
    ]
    terminal_nodes = {"T_LINE1_1": "TN1", "T_LINE1_2": "TN2", "T_GEN1": "TN2"}
    for tid, node in terminal_nodes.items():
        tp.append(("Terminal", tid, {"Terminal.TopologicalNode": (R, node)}))
    G = nx.read_cgmes(
        io.BytesIO(document(eq_objects(with_nodes=False))),
        io.BytesIO(document(tp)),
    )
    assert set(G) == {"TN1", "TN2"}
    assert G.nodes["TN1"]["voltage_level"] == "North 110"
    assert G.nodes["TN2"] == {
        "kind": "TopologicalNode",
        "nominal_voltage": 110.0,
        "equipment": [
            {
                "mrid": "GEN1",
                "kind": "SynchronousMachine",
                "name": "Plant",
                "connected": True,
            }
        ],
    }
    assert list(G.edges(keys=True)) == [("TN1", "TN2", "LINE1")]


def test_collapse_switches():
    ssh = [("Breaker", "BRK1", {"Switch.open": "false"})]
    G = nx.read_cgmes(
        io.BytesIO(document(eq_objects())),
        io.BytesIO(ssh_document(ssh)),
        collapse_switches=True,
    )
    # BRK1 merges CN1 and CN2; DIS2 merges CN3 and CN4 (DIS1 is open).
    assert sorted(G) == ["CN1", "CN3", "CN5", "CN6", "TR3"]
    assert sorted(G.nodes["CN1"]["connectivity_nodes"]) == ["CN1", "CN2"]
    assert sorted(G.nodes["CN3"]["connectivity_nodes"]) == ["CN3", "CN4"]
    assert [e["mrid"] for e in G.nodes["CN3"]["equipment"]] == ["LOAD1"]
    assert not any(d.get("switch") for *_, d in G.edges(data=True))
    assert G.number_of_edges("CN1", "CN6") == 2
    assert "equipment" not in G.nodes["CN5"]


def test_sources(tmp_path):
    eq, ssh = document(eq_objects()), ssh_document(SSH)
    expected = nx.read_cgmes(io.BytesIO(eq), io.BytesIO(ssh))

    (tmp_path / "m_EQ.xml").write_bytes(eq)
    (tmp_path / "m_SSH.xml").write_bytes(ssh)
    (tmp_path / "notes.txt").write_text("ignored")
    archive = tmp_path / "zipped" / "model.zip"
    archive.parent.mkdir()
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("m_EQ.xml", eq)
        zf.writestr("m_SSH.xml", ssh)
        zf.writestr("readme.md", "ignored")
    buffer = io.BytesIO(archive.read_bytes())

    for sources in (
        [tmp_path / "m_EQ.xml", str(tmp_path / "m_SSH.xml")],
        [tmp_path],
        [archive],
        [archive.parent],
        [buffer],
    ):
        G = nx.read_cgmes(*sources)
        assert nx.utils.edges_equal(
            G.edges(keys=True, data=True), expected.edges(keys=True, data=True)
        )


def test_not_rdf():
    with pytest.raises(nx.NetworkXError, match="not a CIM RDF/XML"):
        nx.read_cgmes(io.BytesIO(b"<graphml/>"))


def test_no_terminals():
    with pytest.raises(nx.NetworkXError, match="EQ profile"):
        nx.read_cgmes(io.BytesIO(document(EQ)))


def test_tolerates_odd_values():
    objects = eq_objects()
    objects.append(
        (
            "Terminal",
            "T_ODD",
            {
                "Terminal.ConductingEquipment": (R, "ODD"),
                "Terminal.ConnectivityNode": (R, "CN6"),
                "ACDCTerminal.sequenceNumber": "first",
            },
        )
    )
    objects.append(("ACLineSegment", "ODD2", {"ACLineSegment.r": "n/a"}))
    objects.append(
        (
            "Terminal",
            "T_ODD2_1",
            {
                "Terminal.ConductingEquipment": (R, "ODD2"),
                "Terminal.ConnectivityNode": (R, "CN5"),
            },
        )
    )
    objects.append(
        (
            "Terminal",
            "T_ODD2_2",
            {
                "Terminal.ConductingEquipment": (R, "ODD2"),
                "Terminal.ConnectivityNode": (R, "CN6"),
            },
        )
    )
    G = nx.read_cgmes(io.BytesIO(document(objects)))
    # Equipment that is only known through its terminal has no kind.
    assert {"mrid": "ODD", "connected": True} in G.nodes["CN6"]["equipment"]
    assert G.edges["CN5", "CN6", "ODD2"] == {
        "kind": "ACLineSegment",
        "status": "closed",
    }


def test_against_pypowsybl(tmp_path):
    pp = pytest.importorskip("pypowsybl")
    network = pp.network.create_four_substations_node_breaker_network()
    network.save(str(tmp_path / "four"), format="CGMES")
    G = nx.read_cgmes(tmp_path)

    switches = network.get_switches()
    edges = {k: d for *_, k, d in G.edges(keys=True, data=True)}
    for switch_id, row in switches.iterrows():
        assert edges[switch_id]["status"] == ("open" if row["open"] else "closed")
    kinds = [d["kind"] for d in edges.values()]
    assert kinds.count("ACLineSegment") == len(network.get_lines())
    assert kinds.count("PowerTransformer") == len(network.get_2_windings_transformers())
    loads = [
        e
        for _, eq in G.nodes(data="equipment")
        if eq
        for e in eq
        if e["kind"] == "EnergyConsumer"
    ]
    assert len(loads) == len(network.get_loads())
