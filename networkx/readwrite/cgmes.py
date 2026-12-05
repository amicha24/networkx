"""
*****
CGMES
*****

Read power grid models in the Common Grid Model Exchange Standard (CGMES).

CGMES is the ENTSO-E profile of the IEC Common Information Model (CIM) used by
European transmission and distribution system operators to exchange grid
models. A model is a set of RDF/XML files, one per *profile*: Equipment (EQ),
Steady State Hypothesis (SSH), Topology (TP), State Variables (SV) and
others, usually shipped together in a zip archive.

The reader builds a :class:`~networkx.MultiGraph` in which

- nodes are connectivity nodes (node-breaker models) or topological nodes
  (bus-branch models),
- each conducting equipment with two terminals (line segment, switch,
  two-winding transformer, series compensator, ...) is an edge keyed by its
  mRID,
- equipment with three or more terminals (three-winding transformers, and
  AC/DC converters with their AC terminal and DC terminals) is a node of its
  own, joined to each of its terminals' nodes, and
- equipment with a single terminal (loads, generators, shunts, busbar
  sections, DC grounds, ...) is listed in the ``"equipment"`` attribute of
  its node.

The DC side of HVDC links is included: DC nodes are nodes with
``dc=True``, DC line segments are edges between them, and each converter
joins its AC node to its DC nodes, so an HVDC link appears as a path
AC node - converter - DC node - DC line - DC node - converter - AC node.

Switch states and terminal connection status are taken from the SSH profile
when it is given, and from the ``Switch.normalOpen`` attribute of the EQ
profile otherwise. Open switches and equipment with a disconnected terminal
get ``status="open"``, which is the convention used by
:mod:`networkx.algorithms.distribution_grids`.

References
----------
.. [1] ENTSO-E, "Common Grid Model Exchange Standard (CGMES)",
   https://www.entsoe.eu/data/cim/cim-for-grid-models-exchange/
"""

import os
import zipfile
from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path
from xml.etree import ElementTree as ET

import networkx as nx

__all__ = ["read_cgmes"]

_RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
_DC_EQUIPMENT_KEYS = (
    "DCTerminal.DCConductingEquipment",
    "ACDCConverterDCTerminal.DCConductingEquipment",
)


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _mrid(ref):
    """Normalize an RDF identifier or reference to a bare mRID.

    ``rdf:ID="_x"``, ``rdf:about="#_x"``, ``rdf:about="urn:uuid:x"`` and
    ``rdf:resource="#_x"`` all become ``"x"``.
    """
    return ref.strip().removeprefix("#").removeprefix("urn:uuid:").removeprefix("_")


def _open_documents(sources, stack):
    """Yield binary file objects for every XML document in `sources`."""
    for src in sources:
        if isinstance(src, str | os.PathLike):
            path = Path(src)
            if path.is_dir():
                children = sorted(
                    p for p in path.iterdir() if p.suffix.lower() in (".xml", ".zip")
                )
                yield from _open_documents(children, stack)
            elif zipfile.is_zipfile(path):
                archive = stack.enter_context(zipfile.ZipFile(path))
                yield from _zip_members(archive, stack)
            else:
                yield stack.enter_context(open(path, "rb"))  # noqa: SIM115
        else:
            start = src.tell()
            is_zip = zipfile.is_zipfile(src)
            src.seek(start)
            if is_zip:
                archive = stack.enter_context(zipfile.ZipFile(src))
                yield from _zip_members(archive, stack)
            else:
                yield src


def _zip_members(archive, stack):
    for name in sorted(archive.namelist()):
        if name.lower().endswith(".xml"):
            yield stack.enter_context(archive.open(name))


def _parse(stream, objects):
    """Merge the RDF objects of one document into `objects`."""
    depth = 0
    for event, elem in ET.iterparse(stream, events=("start", "end")):
        if event == "start":
            if depth == 0 and _local(elem.tag) != "RDF":
                raise nx.NetworkXError(
                    f"not a CIM RDF/XML document: root element is {elem.tag!r}"
                )
            depth += 1
            continue
        depth -= 1
        if depth != 1:
            continue
        cls = _local(elem.tag)
        defined = elem.get(f"{_RDF}ID")
        ident = defined if defined is not None else elem.get(f"{_RDF}about")
        if ident is None or cls == "FullModel":
            elem.clear()
            continue
        obj = objects.setdefault(_mrid(ident), {"class": cls})
        if defined is not None:
            obj["class"] = cls
        for child in elem:
            ref = child.get(f"{_RDF}resource")
            value = _mrid(ref) if ref is not None else (child.text or "").strip()
            obj[_local(child.tag)] = value
        elem.clear()


def _float(obj, key):
    try:
        return float(obj[key])
    except (KeyError, ValueError):
        return None


def _bool(obj, key):
    value = obj.get(key)
    return None if value is None else value.strip().lower() == "true"


def _clean(attrs):
    return {k: v for k, v in attrs.items() if v is not None}


class _Model:
    """Lookups over the merged CIM objects."""

    def __init__(self, objects):
        self.objects = objects

    def get(self, mrid, key=None):
        obj = self.objects.get(mrid, {})
        return obj if key is None else obj.get(key)

    def name(self, mrid):
        return self.get(mrid, "IdentifiedObject.name")

    def nominal_voltage(self, base_voltage):
        return _float(self.get(base_voltage), "BaseVoltage.nominalVoltage")

    def voltage_level(self, container):
        cls = self.get(container, "class")
        if cls == "VoltageLevel":
            return container
        if cls == "Bay":
            return self.get(container, "Bay.VoltageLevel")
        return None

    def equipment_substation(self, equipment):
        container = self.get(equipment, "Equipment.EquipmentContainer")
        cls = self.get(container, "class")
        if cls == "Substation":
            substation = container
        elif cls == "DCConverterUnit":
            substation = self.get(container, "DCConverterUnit.Substation")
        else:
            vl = self.voltage_level(container)
            substation = vl and self.get(vl, "VoltageLevel.Substation")
        return substation and self.name(substation)

    def dc_node_attrs(self, node):
        obj = self.get(node)
        container = obj.get("DCNode.DCEquipmentContainer") or obj.get(
            "DCTopologicalNode.DCEquipmentContainer"
        )
        substation = self.get(container, "DCConverterUnit.Substation")
        return _clean(
            {
                "kind": obj.get("class"),
                "name": obj.get("IdentifiedObject.name"),
                "dc": True,
                "dc_container": container and self.name(container),
                "substation": substation and self.name(substation),
            }
        )

    def node_attrs(self, node):
        obj = self.get(node)
        container = obj.get("ConnectivityNode.ConnectivityNodeContainer") or obj.get(
            "TopologicalNode.ConnectivityNodeContainer"
        )
        vl = self.voltage_level(container)
        base_voltage = (vl and self.get(vl, "VoltageLevel.BaseVoltage")) or obj.get(
            "TopologicalNode.BaseVoltage"
        )
        substation = vl and self.get(vl, "VoltageLevel.Substation")
        return _clean(
            {
                "kind": obj.get("class"),
                "name": obj.get("IdentifiedObject.name"),
                "voltage_level": vl and self.name(vl),
                "substation": substation and self.name(substation),
                "nominal_voltage": self.nominal_voltage(base_voltage),
            }
        )


@nx._dispatchable(graphs=None, returns_graph=True)
def read_cgmes(*sources, collapse_switches=False, include_dc=True):
    """Read a CGMES grid model into a multigraph.

    Parameters
    ----------
    *sources : paths, directories or binary file objects
        The model files. Each may be an RDF/XML document, a zip archive of
        documents, or a directory whose ``.xml`` and ``.zip`` files are all
        read. Give at least the Equipment (EQ) profile; add the Steady State
        Hypothesis (SSH) profile for the actual switch states, and the
        Topology (TP) profile for bus-branch models whose terminals refer to
        topological nodes. Other profiles are read but not used.
    collapse_switches : bool, optional (default=False)
        If True, merge nodes joined by closed switches and drop all switch
        edges, turning a node-breaker model into a bus-branch view. Each
        merged node keeps the attributes of one of its members and lists all
        of them in ``"connectivity_nodes"``.
    include_dc : bool, optional (default=True)
        If True, include DC nodes, DC line segments and the DC side of AC/DC
        converters. If False, only the AC network is built and converters
        are listed as single-terminal equipment at their AC node.

    Returns
    -------
    G : MultiGraph
        Nodes are labelled by mRID and have the attributes, where known:

        - ``"kind"``: ``"ConnectivityNode"``, ``"TopologicalNode"``,
          ``"DCNode"``, ``"DCTopologicalNode"``, or the class of a
          multi-terminal equipment such as ``"PowerTransformer"`` or
          ``"VsConverter"``.
        - ``"name"``, ``"voltage_level"``, ``"substation"``: names from the
          model.
        - ``"nominal_voltage"``: in kV.
        - ``"dc"``: True for DC nodes, which also have ``"dc_container"``,
          the name of their DC converter unit or DC line.
        - ``"rated_udc"``: rated DC voltage in kV, for converter nodes.
        - ``"equipment"``: list of dicts describing the single-terminal
          equipment at the node, each with ``"mrid"``, ``"kind"`` (the CIM
          class), ``"name"`` and ``"connected"``.

        Edges are keyed by the mRID of their equipment and have:

        - ``"kind"``: the CIM class, such as ``"ACLineSegment"``,
          ``"Breaker"`` or ``"PowerTransformer"``.
        - ``"name"``.
        - ``"status"``: ``"open"`` if the equipment is an open switch or has
          a disconnected terminal, ``"closed"`` otherwise.
        - ``"switch"``: True for switches.
        - ``"normal_open"``: the normal state of a switch.
        - ``"r"``, ``"x"`` (ohm), ``"length"`` (km) and
          ``"nominal_voltage"`` (kV) for line segments, when given; DC line
          segments have ``"r"`` and ``"length"``.
        - ``"side"``: ``"ac"`` or ``"dc"`` on the edges of a converter.
        - ``"rated_u"`` (kV) and ``"r"``, ``"x"`` for transformer windings,
          when given. A two-winding transformer edge has ``"rated_u"`` as a
          tuple ordered by terminal sequence number.

    Raises
    ------
    NetworkXError
        If a document is not CIM RDF/XML, or if no terminal can be placed
        on a node, which usually means the EQ profile (or, for bus-branch
        models, the TP profile) is missing.

    See Also
    --------
    networkx.algorithms.distribution_grids

    Notes
    -----
    Both CGMES 2.4.15 and CGMES 3.0 documents are accepted: identifiers may
    be given as ``rdf:ID``, ``rdf:about="#_..."`` or
    ``rdf:about="urn:uuid:..."``, and are normalized to the bare mRID.
    Class and property names are matched without their namespace.

    DC switches and the DC topology of bus-branch models
    (``DCTopologicalNode``) are read like their AC counterparts.

    The analysis functions in :mod:`networkx.algorithms.distribution_grids`
    need a simple graph. Convert with ``nx.Graph(G)`` only after checking
    that there are no parallel edges, since parallel switch states would
    otherwise be merged.

    Examples
    --------
    >>> G = nx.read_cgmes("model_EQ.xml", "model_SSH.xml")  # doctest: +SKIP
    >>> G = nx.read_cgmes("model.zip")  # doctest: +SKIP

    Open breakers and the buses they cut off:

    >>> open_breakers = [  # doctest: +SKIP
    ...     k
    ...     for u, v, k, d in G.edges(keys=True, data=True)
    ...     if d["kind"] == "Breaker" and d["status"] == "open"
    ... ]

    References
    ----------
    .. [1] ENTSO-E, "Common Grid Model Exchange Standard (CGMES)",
       https://www.entsoe.eu/data/cim/cim-for-grid-models-exchange/
    """
    objects = {}
    with ExitStack() as stack:
        for stream in _open_documents(sources, stack):
            _parse(stream, objects)
    model = _Model(objects)

    terminals = defaultdict(list)
    for mrid, obj in objects.items():
        if obj["class"] == "Terminal" and "Terminal.ConductingEquipment" in obj:
            dc = False
            equipment = obj["Terminal.ConductingEquipment"]
            node = obj.get("Terminal.ConnectivityNode") or obj.get(
                "Terminal.TopologicalNode"
            )
        elif include_dc and any(k in obj for k in _DC_EQUIPMENT_KEYS):
            dc = True
            equipment = next(obj[k] for k in _DC_EQUIPMENT_KEYS if k in obj)
            node = obj.get("DCBaseTerminal.DCNode") or obj.get(
                "DCBaseTerminal.DCTopologicalNode"
            )
        else:
            continue
        if node is None:
            continue
        try:
            seq = int(float(obj.get("ACDCTerminal.sequenceNumber", 0)))
        except ValueError:
            seq = 0
        connected = _bool(obj, "ACDCTerminal.connected") is not False
        # AC terminals sort before DC terminals of the same equipment.
        terminals[equipment].append((dc, seq, mrid, node, connected))
    if not terminals:
        raise nx.NetworkXError(
            "no terminal could be placed on a node; include the EQ profile "
            "(and the TP profile for bus-branch models)"
        )

    windings = {}
    for mrid, obj in objects.items():
        if "TransformerEnd.Terminal" in obj:
            windings[obj["TransformerEnd.Terminal"]] = obj

    G = nx.MultiGraph()
    nodes = {(node, dc) for terms in terminals.values() for dc, _, _, node, _ in terms}
    for node, dc in sorted(nodes, key=str):
        attrs = model.dc_node_attrs(node) if dc else model.node_attrs(node)
        G.add_node(node, **attrs)

    for equipment, terms in terminals.items():
        terms.sort()
        obj = model.get(equipment)
        info = _clean(
            {"kind": obj.get("class"), "name": obj.get("IdentifiedObject.name")}
        )
        connected = all(c for *_, c in terms)

        if len(terms) == 1:
            node = terms[0][3]
            entry = {"mrid": equipment, **info, "connected": connected}
            G.nodes[node].setdefault("equipment", []).append(entry)
            continue

        is_switch = "Switch.open" in obj or "Switch.normalOpen" in obj
        is_open = not connected
        attrs = dict(info)
        if is_switch:
            attrs["switch"] = True
            normal_open = _bool(obj, "Switch.normalOpen")
            if normal_open is not None:
                attrs["normal_open"] = normal_open
            state = _bool(obj, "Switch.open")
            if state is None:
                state = bool(normal_open)
            is_open = is_open or state
        attrs.update(
            _clean(
                {
                    "r": _float(obj, "ACLineSegment.r")
                    if "ACLineSegment.r" in obj
                    else _float(obj, "DCLineSegment.resistance"),
                    "x": _float(obj, "ACLineSegment.x"),
                    "length": _float(obj, "Conductor.length")
                    if "Conductor.length" in obj
                    else _float(obj, "DCLineSegment.length"),
                    "nominal_voltage": model.nominal_voltage(
                        obj.get("ConductingEquipment.BaseVoltage")
                    ),
                }
            )
        )
        attrs["status"] = "open" if is_open else "closed"

        ends = [windings.get(t) for _, _, t, _, _ in terms]
        if len(terms) == 2:
            if any(ends):
                rated = tuple(
                    _float(e or {}, "PowerTransformerEnd.ratedU") for e in ends
                )
                attrs["rated_u"] = rated
                rs = [_float(e or {}, "PowerTransformerEnd.r") for e in ends]
                xs = [_float(e or {}, "PowerTransformerEnd.x") for e in ends]
                if any(r is not None for r in rs):
                    attrs["r"] = sum(r for r in rs if r is not None)
                if any(x is not None for x in xs):
                    attrs["x"] = sum(x for x in xs if x is not None)
            G.add_edge(terms[0][3], terms[1][3], key=equipment, **attrs)
            continue

        # Three or more terminals: a star point for the equipment itself.
        G.add_node(
            equipment,
            **info,
            **_clean(
                {
                    "substation": model.equipment_substation(equipment),
                    "rated_udc": _float(obj, "ACDCConverter.ratedUdc"),
                }
            ),
        )
        mixed = len({dc for dc, *_ in terms}) == 2
        for (dc, _, _, node, _), end in zip(terms, ends):
            winding = _clean(
                {
                    "rated_u": _float(end or {}, "PowerTransformerEnd.ratedU"),
                    "r": _float(end or {}, "PowerTransformerEnd.r"),
                    "x": _float(end or {}, "PowerTransformerEnd.x"),
                    "side": ("dc" if dc else "ac") if mixed else None,
                }
            )
            G.add_edge(equipment, node, key=equipment, **attrs, **winding)

    if collapse_switches:
        G = _collapse_switches(G)
    return G


def _collapse_switches(G):
    """Merge nodes joined by closed switches; drop every switch edge."""
    rep = {v: v for v in G}

    def find(v):
        while rep[v] != v:
            rep[v] = rep[rep[v]]
            v = rep[v]
        return v

    for u, v, d in G.edges(data=True):
        if d.get("switch") and d["status"] == "closed":
            ru, rv = find(u), find(v)
            if ru != rv:
                rep[max(ru, rv, key=str)] = min(ru, rv, key=str)

    groups = defaultdict(list)
    for v in G:
        groups[find(v)].append(v)

    H = nx.MultiGraph()
    for root, members in groups.items():
        attrs = dict(G.nodes[root])
        equipment = [e for m in members for e in G.nodes[m].get("equipment", [])]
        attrs.pop("equipment", None)
        if equipment:
            attrs["equipment"] = equipment
        attrs["connectivity_nodes"] = members
        H.add_node(root, **attrs)
    for u, v, k, d in G.edges(keys=True, data=True):
        if not d.get("switch"):
            H.add_edge(find(u), find(v), key=k, **d)
    return H
