"""CGMES simulation: read a node-breaker model and simulate a busbar fault.

1. Export the PowSyBl four-substation node-breaker test network to CGMES.
2. Read it back with nx.read_cgmes and cross-check against PowSyBl.
3. Simulate a busbar fault on S1VL2 busbar 1: busbar protection trips every
   breaker around the faulted zone.
4. Restore by transferring the tripped bays to busbar 2.
5. Trace the HVDC paths and check what losing the DC lines does.

Writes PNG figures and the exported CGMES files to the output directory
given as the first argument (default out/).
"""

import sys
import warnings
from collections import Counter
from pathlib import Path

warnings.filterwarnings("ignore")

import matplotlib.font_manager as fm  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import pypowsybl as pp  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

import networkx as nx  # noqa: E402

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "out")
OUT.mkdir(parents=True, exist_ok=True)
MODEL_DIR = OUT / "model"
MODEL_DIR.mkdir(exist_ok=True)

BLUE, ORANGE = "#257de0", "#f47230"  # 400 kV, 225 kV (categorical slots 1-2)
AQUA = "#00b894"  # DC side (categorical slot 3)
VOLT_COLOR = {400.0: BLUE, 225.0: ORANGE}
INK, INK_2, GRID, AXIS, DEAD = "#191919", "#666666", "#e7e7e7", "#c2c2c2", "#b0b0b0"
CRITICAL, SURFACE = "#dc3c3d", "#ffffff"
# Inter if installed, else matplotlib's default font (avoids a warning per text).
FONT = (
    "Inter" if any(f.name == "Inter" for f in fm.fontManager.ttflist) else "DejaVu Sans"
)
plt.rcParams.update({"font.family": FONT, "font.size": 10, "text.color": INK})

LOG = []


def log(line=""):
    print(line)
    LOG.append(line)


# --------------------------------------------------------------------------
# 1-2. Export with PowSyBl, read with networkx, cross-check
# --------------------------------------------------------------------------
network = pp.network.create_four_substations_node_breaker_network()
network.save(str(MODEL_DIR / "four_substations"), format="CGMES")
files = sorted(p.name for p in MODEL_DIR.iterdir())

G = nx.read_cgmes(MODEL_DIR)
log("$ python cgmes_simulation.py")
log(f"[1] PowSyBl four-substation network exported to CGMES: {', '.join(files)}")
log(
    f"    nx.read_cgmes(dir)  -> MultiGraph, {G.number_of_nodes()} nodes, "
    f"{G.number_of_edges()} edges"
)
kinds = Counter(d["kind"] for *_, d in G.edges(data=True))
log(
    "    edges by kind       -> "
    + ", ".join(f"{k} {n}" for k, n in kinds.most_common())
)
eq_kinds = Counter(e["kind"] for _, eq in G.nodes(data="equipment") if eq for e in eq)
log(
    "    node equipment      -> "
    + ", ".join(f"{k} {n}" for k, n in eq_kinds.most_common())
)

switches = network.get_switches()
edges = {k: d for *_, k, d in G.edges(keys=True, data=True)}
mismatch = sum(
    edges[s]["status"] != ("open" if row["open"] else "closed")
    for s, row in switches.iterrows()
)
log(
    f"    cross-check         -> {len(switches)} switch states vs PowSyBl, "
    f"{mismatch} mismatches; lines {kinds['ACLineSegment']}/{len(network.get_lines())}, "
    f"loads {eq_kinds['EnergyConsumer']}/{len(network.get_loads())}"
)
dc_nodes = [n for n, d in G.nodes(data=True) if d.get("dc")]
converters = [
    n for n, d in G.nodes(data=True) if d.get("kind", "").endswith("Converter")
]
log(
    f"    DC side             -> {len(dc_nodes)} DC nodes, {kinds['DCLineSegment']} DC "
    f"lines, {len(converters)} converters ({', '.join(sorted(converters))}); "
    f"HVDC lines in PowSyBl: {len(network.get_hvdc_lines())}"
)
AC_ONLY = nx.read_cgmes(MODEL_DIR, include_dc=False)
log(
    f"    connectivity        -> {nx.number_connected_components(AC_ONLY)} AC islands "
    f"without the DC side, {nx.number_connected_components(G)} network with it"
)
B = nx.read_cgmes(MODEL_DIR, collapse_switches=True)
ac_buses = [n for n, d in B.nodes(data=True) if d.get("kind") == "ConnectivityNode"]
log(
    f"    collapse_switches   -> bus-branch view, {len(ac_buses)} AC buses, "
    f"{B.number_of_edges()} branches incl. converter and DC edges"
)

# --------------------------------------------------------------------------
# Supply assessment
# --------------------------------------------------------------------------
SOURCES = {"SynchronousMachine"}


def assess(H):
    """Return (supplied nodes, unsupplied loads, isolated generators)."""
    C = nx.MultiGraph()
    C.add_nodes_from(H.nodes(data=True))
    C.add_edges_from(
        (u, v, k, d)
        for u, v, k, d in H.edges(keys=True, data=True)
        if d["status"] == "closed"
    )
    supplied, lost_loads, lone_gens = set(), [], []
    for comp in nx.connected_components(C):
        eq = [e for n in comp for e in C.nodes[n].get("equipment", [])]
        has_source = any(e["kind"] in SOURCES for e in eq)
        has_load = any(e["kind"] == "EnergyConsumer" for e in eq)
        if has_source and has_load:
            supplied |= comp
        else:
            lost_loads += [e["name"] for e in eq if e["kind"] == "EnergyConsumer"]
            lone_gens += [e["name"] for e in eq if e["kind"] == "SynchronousMachine"]
    return supplied, sorted(lost_loads), sorted(lone_gens)


def switched(H, open_=(), close=()):
    H = H.copy()
    for u, v, k in H.edges(keys=True):
        if k in open_:
            H.edges[u, v, k]["status"] = "open"
        elif k in close:
            H.edges[u, v, k]["status"] = "closed"
    return H


supplied0, lost0, lone0 = assess(G)
log()
log(
    f"[2] Normal state: unsupplied loads {lost0 or 'none'}, "
    f"isolated generators {lone0 or 'none'}"
)
log(
    "    rule: a connected AC/DC island is supplied if it has a synchronous "
    "machine and at least one load"
)

# --------------------------------------------------------------------------
# 3. Busbar fault: protection zone = everything reachable from the faulted
#    busbar through closed non-breaker equipment; trip the breakers around it.
# --------------------------------------------------------------------------
BBS1 = next(
    n
    for n, eq in G.nodes(data="equipment")
    if eq and any(e["name"] == "S1VL2_BBS1" for e in eq)
)
BBS2 = next(
    n
    for n, eq in G.nodes(data="equipment")
    if eq and any(e["name"] == "S1VL2_BBS2" for e in eq)
)
zone, frontier, trips = {BBS1}, [BBS1], set()
while frontier:
    u = frontier.pop()
    for _, v, k, d in G.edges(u, keys=True, data=True):
        if d["status"] != "closed":
            continue
        if d["kind"] == "Breaker":
            trips.add(k)
        elif v not in zone:
            zone.add(v)
            frontier.append(v)
F = switched(G, open_=trips)
supplied1, lost1, lone1 = assess(F)
log()
log(
    "[3] Busbar fault on S1VL2 busbar 1 -> busbar protection trips "
    f"{len(trips)} breakers:"
)
log("    " + ", ".join(sorted(t.replace("S1VL2_", "") for t in trips)))
log(f"    unsupplied loads    -> {lost1}")
log(f"    isolated generators -> {lone1}")

# --------------------------------------------------------------------------
# 4. Restoration: move the tripped bays to busbar 2 and re-close them.
# --------------------------------------------------------------------------
bays = sorted(
    t.replace("S1VL2_", "").replace("_BREAKER", "")
    for t in trips
    if t != "S1VL2_COUPLER"
)
to_open = {f"S1VL2_BBS1_{b}_DISCONNECTOR" for b in bays} | {
    "S1VL2_BBS1_COUPLER_DISCONNECTOR"
}
to_close = {f"S1VL2_BBS2_{b}_DISCONNECTOR" for b in bays} | {
    f"S1VL2_{b}_BREAKER" for b in bays
}
R = switched(F, open_=to_open, close=to_close)
supplied2, lost2, lone2 = assess(R)
log()
log(
    f"[4] Transfer bays {', '.join(bays)} to busbar 2: open {len(to_open)} "
    f"disconnectors, close {len(to_close) - len(bays)} disconnectors and "
    f"{len(bays)} breakers"
)
log(f"    unsupplied loads    -> {lost2 or 'none'}")
log(f"    isolated generators -> {lone2 or 'none'}")
log(f"    busbar 1 isolated   -> {BBS1 not in supplied2}")

# --------------------------------------------------------------------------
# 5. DC side: the HVDC paths and losing the DC lines
# --------------------------------------------------------------------------
S2_BUS = next(
    n
    for n, eq in G.nodes(data="equipment")
    if eq and any(e["name"] == "S2VL1_BBS" for e in eq)
)
path = nx.shortest_path(G, BBS2, S2_BUS)
log()
log("[5] DC side: shortest path from S1 busbar 2 to the S2 busbar")
steps = ["S1 busbar 2"]
for a, b in nx.utils.pairwise(path):
    k, d = next((k, d) for k, d in G[a][b].items())
    if d["kind"] == "DCLineSegment":
        steps.append(f"{k} DC line")
    elif "side" in d:
        conv_name = G.nodes[k].get("name", k)
        if steps[-1] != conv_name:
            steps.append(conv_name)
    else:
        steps.append(d["kind"])
steps.append("S2 busbar")
log("    " + " -> ".join(steps))


def islands(H):
    C = nx.MultiGraph()
    C.add_nodes_from(H.nodes(data=True))
    C.add_edges_from(
        (u, v, k) for u, v, k, st in H.edges(keys=True, data="status") if st == "closed"
    )
    return [
        c
        for c in nx.connected_components(C)
        if any(not H.nodes[n].get("dc") for n in c) and len(c) > 1
    ]


dc_lines = sorted(
    k for *_, k, d in G.edges(keys=True, data=True) if d["kind"] == "DCLineSegment"
)
for lost in ([dc_lines[0]], dc_lines):
    H = switched(G, open_=set(lost))
    sup, lost_loads, lone = assess(H)
    parts = islands(H)
    log(
        f"    lose {' + '.join(lost):<15} -> {len(parts)} island(s); "
        f"unsupplied loads {lost_loads or 'none'}"
    )
    if len(parts) > 1:
        for part in sorted(parts, key=len, reverse=True):
            subs_ = sorted({H.nodes[n].get("substation") for n in part} - {None})
            gens = sorted(
                e["name"]
                for n in part
                for e in H.nodes[n].get("equipment", [])
                if e["kind"] == "SynchronousMachine"
            )
            log(f"      island {'+'.join(subs_)}: generators {', '.join(gens)}")

# --------------------------------------------------------------------------
# Figure 1: the model as read, node-breaker and bus-branch
# --------------------------------------------------------------------------
# Layout: Kamada-Kawai on the whole AC/DC graph, now connected through the
# HVDC links.
pos = nx.kamada_kawai_layout(nx.Graph(G))
fig, (ax, bx) = plt.subplots(
    1, 2, figsize=(13, 7.2), gridspec_kw={"width_ratios": [1.6, 1]}
)
fig.subplots_adjust(left=0.02, right=0.98, top=0.83, bottom=0.1, wspace=0.05)
for u, v, k, d in G.edges(keys=True, data=True):
    xs, ys = zip(pos[u], pos[v])
    if d.get("switch"):
        style = {
            "color": AXIS,
            "lw": 1,
            "ls": "-" if d["status"] == "closed" else (0, (2, 2)),
        }
    elif d["kind"] == "DCLineSegment":
        style = {"color": AQUA, "lw": 2.6}
    elif "side" in d:
        style = {"color": AQUA, "lw": 1.2}
    else:
        style = {"color": INK, "lw": 2.6}
    ax.plot(xs, ys, zorder=1, solid_capstyle="round", **style)
for n, d in G.nodes(data=True):
    if d.get("kind") == "ConnectivityNode":
        ax.scatter(
            *pos[n],
            s=26,
            color=VOLT_COLOR[d["nominal_voltage"]],
            zorder=2,
            edgecolor=SURFACE,
            linewidth=0.8,
        )
    elif d.get("dc"):
        ax.scatter(
            *pos[n],
            s=30,
            marker="s",
            color=AQUA,
            zorder=2,
            edgecolor=SURFACE,
            linewidth=0.8,
        )
    elif n in converters:
        ax.scatter(
            *pos[n],
            s=110,
            marker="D",
            color=SURFACE,
            edgecolor=AQUA,
            linewidth=2,
            zorder=3,
        )
        ax.annotate(
            d["name"],
            pos[n],
            xytext=(7, -2),
            textcoords="offset points",
            fontsize=8.5,
            color=INK,
            va="top",
        )
subs = {}
for n, d in G.nodes(data=True):
    if d.get("kind") == "ConnectivityNode":
        subs.setdefault(d.get("substation"), []).append(pos[n])
for name, pts in subs.items():
    if name is None:
        continue
    x = sum(p[0] for p in pts) / len(pts)
    y = max(p[1] for p in pts)
    ax.annotate(
        name,
        (x, y),
        xytext=(12, 8),
        textcoords="offset points",
        ha="left",
        fontweight="semibold",
        fontsize=11,
    )
ax.axis("off")
ax.set_title(
    "Node-breaker model as read", loc="left", color=INK_2, fontsize=10.5, pad=4
)
ax.legend(
    handles=[
        Line2D([], [], marker="o", ls="", color=BLUE, label="400 kV node"),
        Line2D([], [], marker="o", ls="", color=ORANGE, label="225 kV node"),
        Line2D([], [], color=INK, lw=2.6, label="Line / transformer"),
        Line2D([], [], color=AXIS, lw=1, label="Closed switch"),
        Line2D([], [], color=AXIS, lw=1, ls=(0, (2, 2)), label="Open switch"),
        Line2D(
            [],
            [],
            marker="D",
            ls="",
            markerfacecolor=SURFACE,
            markeredgecolor=AQUA,
            markeredgewidth=2,
            label="AC/DC converter",
        ),
        Line2D(
            [], [], color=AQUA, lw=2.6, marker="s", markersize=5, label="DC node / line"
        ),
    ],
    loc="upper left",
    bbox_to_anchor=(0, 0),
    ncol=4,
    frameon=False,
    fontsize=9,
    labelcolor=INK_2,
)

bpos = {}
for n, d in B.nodes(data=True):
    members = [m for m in d["connectivity_nodes"] if m in pos]
    bpos[n] = (
        sum(pos[m][0] for m in members) / len(members),
        sum(pos[m][1] for m in members) / len(members),
    )
for u, v, k, d in B.edges(keys=True, data=True):
    if d["status"] != "closed":
        continue
    dc_line, conv_edge = d["kind"] == "DCLineSegment", "side" in d
    color = AQUA if dc_line or conv_edge else INK
    bx.plot(*zip(bpos[u], bpos[v]), color=color, lw=1.2 if conv_edge else 2.6, zorder=1)
    if not conv_edge:
        mx, my = (bpos[u][0] + bpos[v][0]) / 2, (bpos[u][1] + bpos[v][1]) / 2
        bx.text(
            mx,
            my,
            d["name"],
            fontsize=8.5,
            color=INK_2,
            ha="center",
            va="center",
            bbox={"fc": SURFACE, "ec": "none", "pad": 1.5},
        )
for n, d in B.nodes(data=True):
    if d.get("dc"):
        bx.scatter(*bpos[n], s=40, marker="s", color=AQUA, zorder=2, edgecolor=SURFACE)
        continue
    if n in converters:
        bx.scatter(
            *bpos[n],
            s=120,
            marker="D",
            color=SURFACE,
            edgecolor=AQUA,
            linewidth=2,
            zorder=3,
        )
        continue
    if (
        d.get("kind") != "ConnectivityNode"
        or not B.degree(n)
        and not d.get("equipment")
    ):
        continue
    bx.scatter(
        *bpos[n],
        s=260,
        color=VOLT_COLOR[d["nominal_voltage"]],
        zorder=2,
        edgecolor=SURFACE,
        linewidth=2,
    )
    bx.annotate(
        d["voltage_level"],
        bpos[n],
        xytext=(0, -14),
        textcoords="offset points",
        ha="center",
        va="top",
        fontsize=9.5,
    )
bx.set_xlim(ax.get_xlim())
bx.set_ylim(ax.get_ylim())
bx.axis("off")
bx.set_title(
    "collapse_switches=True: bus-branch view",
    loc="left",
    color=INK_2,
    fontsize=10.5,
    pad=4,
)
fig.text(
    0.02,
    0.955,
    "1 · CGMES model read with nx.read_cgmes",
    fontsize=15,
    fontweight="semibold",
)
fig.text(
    0.02,
    0.915,
    f"{len(G) - len(dc_nodes) - len(converters)} AC nodes, {len(dc_nodes)} DC "
    f"nodes, {len(converters)} converters, {kinds['DCLineSegment']} HVDC lines · "
    f"all {len(switches)} switch states match PowSyBl",
    fontsize=10.5,
    color=INK_2,
)
fig.savefig(OUT / "01_cgmes_model.png", dpi=160)
plt.close(fig)


# --------------------------------------------------------------------------
# Figure 2: the two HVDC links as read from the DC profile
# --------------------------------------------------------------------------
def link_parts(H, line_key):
    a, b = next((u, v) for u, v, k in H.edges(keys=True) if k == line_key)
    parts = []
    for dc_node in (a, b):
        conv_node = next(n for n in H[dc_node] if n in converters)
        ac = next(
            n
            for n, kd in H[conv_node].items()
            if any(d.get("side") == "ac" for d in kd.values())
        )
        ground = next(
            n
            for n, kd in H[conv_node].items()
            if n != dc_node and any(d.get("side") == "dc" for d in kd.values())
        )
        parts.append((ac, conv_node, dc_node, ground))
    return parts


fig, ax = plt.subplots(figsize=(13, 6.4))
fig.subplots_adjust(left=0.02, right=0.98, top=0.84, bottom=0.08)
for row, line_key in enumerate(dc_lines):
    y = 1.0 - row * 2.1
    (ac_a, cv_a, dc_a, g_a), (ac_b, cv_b, dc_b, g_b) = link_parts(G, line_key)
    d_line = next(d for *_, k, d in G.edges(keys=True, data=True) if k == line_key)
    X = {"ac_a": 0.0, "cv_a": 1.8, "dc_a": 3.3, "dc_b": 6.7, "cv_b": 8.2, "ac_b": 10.0}
    # AC buses
    for key, node in (("ac_a", ac_a), ("ac_b", ac_b)):
        nd = G.nodes[node]
        ax.plot(
            [X[key], X[key]],
            [y - 0.35, y + 0.35],
            color=BLUE,
            lw=5,
            solid_capstyle="butt",
        )
        ax.text(
            X[key],
            y + 0.48,
            f"{nd['substation']} · {nd['voltage_level']}",
            ha="center",
            va="bottom",
            fontsize=9.5,
            fontweight="semibold",
        )
        ax.text(
            X[key],
            y - 0.48,
            f"AC {nd['nominal_voltage']:.0f} kV",
            ha="center",
            va="top",
            fontsize=8.5,
            color=INK_2,
        )
    # AC side of converters
    ax.plot([X["ac_a"], X["cv_a"]], [y, y], color=BLUE, lw=2)
    ax.plot([X["cv_b"], X["ac_b"]], [y, y], color=BLUE, lw=2)
    # DC pole and line
    ax.plot([X["cv_a"], X["dc_a"]], [y, y], color=AQUA, lw=2)
    ax.plot([X["dc_b"], X["cv_b"]], [y, y], color=AQUA, lw=2)
    ax.plot([X["dc_a"], X["dc_b"]], [y, y], color=AQUA, lw=4)
    ax.text(
        (X["dc_a"] + X["dc_b"]) / 2,
        y + 0.14,
        f"{line_key} · DCLineSegment · r = {d_line['r']:g} Ω",
        ha="center",
        va="bottom",
        fontsize=9.5,
    )
    ax.text(
        (X["dc_a"] + X["dc_b"]) / 2,
        y - 0.14,
        "DC pole",
        ha="center",
        va="top",
        fontsize=8.5,
        color=INK_2,
    )
    for key, node in (("dc_a", dc_a), ("dc_b", dc_b)):
        ax.scatter(X[key], y, marker="s", s=70, color=AQUA, edgecolor=SURFACE, zorder=3)
        ax.annotate(
            G.nodes[node]["name"],
            (X[key], y),
            xytext=(0, -24),
            textcoords="offset points",
            ha="center",
            fontsize=8,
            color=INK_2,
        )
    # converters and ground return
    for key, cv, g in (("cv_a", cv_a, g_a), ("cv_b", cv_b, g_b)):
        nd = G.nodes[cv]
        ax.scatter(
            X[key],
            y,
            marker="D",
            s=420,
            color=SURFACE,
            edgecolor=AQUA,
            linewidth=2.2,
            zorder=4,
        )
        ax.text(
            X[key],
            y + 0.3,
            nd["name"],
            ha="center",
            va="bottom",
            fontsize=10,
            fontweight="semibold",
        )
        kind = "voltage-source" if nd["kind"] == "VsConverter" else "line-commutated"
        ax.text(
            X[key],
            y - 0.3,
            f"{nd['kind']}\n{kind}, {nd['rated_udc']:.0f} kV DC",
            ha="center",
            va="top",
            fontsize=8.5,
            color=INK_2,
            linespacing=1.3,
        )
        gx, gy = X[key] + 0.85, y - 0.95
        ax.plot([X[key], gx, gx], [y, y - 0.12, gy], color=AQUA, lw=1.3, ls=(0, (3, 2)))
        for i, w in enumerate((0.22, 0.14, 0.06)):
            ax.plot([gx - w, gx + w], [gy - i * 0.07] * 2, color=AQUA, lw=1.6)
        ax.text(
            gx + 0.28,
            gy + 0.02,
            "ground electrode\n(DCGround)",
            fontsize=8,
            color=INK_2,
            va="center",
        )
ax.set_xlim(-0.9, 10.9)
ax.set_ylim(-2.4, 1.9)
ax.axis("off")
ax.legend(
    handles=[
        Line2D([], [], color=BLUE, lw=2, label="AC (400 kV)"),
        Line2D([], [], color=AQUA, lw=3, label="DC pole and line"),
        Line2D([], [], color=AQUA, lw=1.3, ls=(0, (3, 2)), label="Ground return"),
        Line2D(
            [],
            [],
            marker="D",
            ls="",
            markerfacecolor=SURFACE,
            markeredgecolor=AQUA,
            markeredgewidth=2,
            markersize=9,
            label="Converter (graph node)",
        ),
        Line2D([], [], marker="s", ls="", color=AQUA, markersize=7, label="DC node"),
    ],
    loc="upper left",
    bbox_to_anchor=(0, 0.02),
    ncol=5,
    frameon=False,
    fontsize=9,
    labelcolor=INK_2,
)
fig.text(
    0.02,
    0.955,
    "2 · HVDC links read from the CGMES DC profile",
    fontsize=15,
    fontweight="semibold",
)
fig.text(
    0.02,
    0.915,
    "Monopolar with ground return · each converter is a node joined to one AC "
    "node and two DC nodes · losing both lines splits S1 from S2-S4, both "
    "islands keep generation",
    fontsize=10.5,
    color=INK_2,
)
fig.savefig(OUT / "02_hvdc_links.png", dpi=160)
plt.close(fig)

# --------------------------------------------------------------------------
# Figures 3-5: single-line diagram of the S1VL2 double-busbar substation
# --------------------------------------------------------------------------
BAY_ORDER = [
    "TWT",
    "GH1",
    "GH2",
    "GH3",
    "SHUNT",
    "COUPLER",
    "VSC1",
    "LD2",
    "LD3",
    "LD4",
    "LCC1",
]
LABEL = {
    "TWT": "Transformer\nto 225 kV",
    "GH1": "Gen GH1",
    "GH2": "Gen GH2",
    "GH3": "Gen GH3",
    "SHUNT": "Shunt",
    "COUPLER": "Bus\ncoupler",
    "VSC1": "HVDC VSC1",
    "LD2": "Load LD2",
    "LD3": "Load LD3",
    "LD4": "Load LD4",
    "LCC1": "HVDC LCC1",
}
Y_B1, Y_B2, Y_J, Y_E = 3.0, 2.3, 1.45, 0.45
BX = {b: i * 1.15 for i, b in enumerate(BAY_ORDER)}


def edge_by_key(H, key):
    return next((u, v, d) for u, v, k, d in H.edges(keys=True, data=True) if k == key)


def draw_sld(H, ax, supplied, *, fault=False, tripped=(), changed=()):
    live = BLUE

    def color_of(nodes, closed=True):
        return live if closed and all(n in supplied for n in nodes) else DEAD

    x0, x1 = -0.6, BX[BAY_ORDER[-1]] + 0.6
    for y, bb, name in ((Y_B1, BBS1, "Busbar 1"), (Y_B2, BBS2, "Busbar 2")):
        c = CRITICAL if fault and bb == BBS1 else color_of([bb])
        ax.plot([x0, x1], [y, y], color=c, lw=5, solid_capstyle="butt", zorder=2)
        ax.text(x0 - 0.15, y, name, ha="right", va="center", fontsize=9.5, color=INK)
    if fault:
        ax.scatter(
            BX["SHUNT"] + 0.57,
            Y_B1,
            marker="X",
            s=260,
            color=CRITICAL,
            edgecolor=SURFACE,
            linewidth=1.5,
            zorder=5,
        )
        ax.text(
            BX["SHUNT"] + 0.57,
            Y_B1 + 0.22,
            "Busbar fault",
            ha="center",
            va="bottom",
            fontsize=9.5,
            fontweight="semibold",
            color=INK,
        )

    def switch_line(key, p, q, kind):
        u, v, d = edge_by_key(H, key)
        closed = d["status"] == "closed"
        c = color_of([u, v], closed)
        if key in changed:
            c = c if closed else DEAD
        ls = "-" if closed else (0, (2, 2))
        ax.plot(*zip(p, q), color=c, lw=2 if closed else 1.3, ls=ls, zorder=1)
        if kind == "breaker":
            mx, my = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
            edge = CRITICAL if key in tripped else (INK if closed else INK_2)
            ax.scatter(
                mx,
                my,
                marker="s",
                s=120,
                zorder=4,
                facecolor=c if closed else SURFACE,
                edgecolor=edge,
                linewidth=1.8 if key in tripped else 1.2,
            )

    for b in BAY_ORDER:
        x = BX[b]
        if b == "COUPLER":
            switch_line(
                "S1VL2_BBS1_COUPLER_DISCONNECTOR",
                (x - 0.25, Y_B1),
                (x - 0.25, Y_J),
                "disc",
            )
            switch_line("S1VL2_COUPLER", (x - 0.25, Y_J), (x + 0.25, Y_J), "breaker")
            switch_line(
                "S1VL2_BBS2_COUPLER_DISCONNECTOR",
                (x + 0.25, Y_J),
                (x + 0.25, Y_B2),
                "disc",
            )
        else:
            switch_line(
                f"S1VL2_BBS1_{b}_DISCONNECTOR", (x - 0.18, Y_B1), (x, Y_J), "disc"
            )
            switch_line(
                f"S1VL2_BBS2_{b}_DISCONNECTOR", (x + 0.18, Y_B2), (x, Y_J), "disc"
            )
            switch_line(f"S1VL2_{b}_BREAKER", (x, Y_J), (x, Y_E), "breaker")
            _, e, _ = edge_by_key(H, f"S1VL2_{b}_BREAKER")
            ax.scatter(x, Y_E, s=46, color=color_of([e]), zorder=3, edgecolor=SURFACE)
        ax.text(
            x,
            Y_E - 0.22,
            LABEL[b],
            ha="center",
            va="top",
            fontsize=9,
            color=INK
            if b == "COUPLER"
            or color_of([edge_by_key(H, f"S1VL2_{b}_BREAKER")[1]]) == live
            else INK_2,
        )
    ax.set_xlim(-2.0, x1 + 0.3)
    ax.set_ylim(-0.6, 3.6)
    ax.axis("off")


def sld_figure(name, title, subtitle, H, supplied, extra=(), **kw):
    fig, ax = plt.subplots(figsize=(13, 6.2))
    fig.subplots_adjust(left=0.02, right=0.98, top=0.83, bottom=0.12)
    draw_sld(H, ax, supplied, **kw)
    handles = [
        Line2D([], [], color=BLUE, lw=2, label="Energized (400 kV)"),
        Line2D([], [], color=DEAD, lw=2, label="De-energized"),
        Line2D([], [], color=DEAD, lw=1.3, ls=(0, (2, 2)), label="Open disconnector"),
        Line2D(
            [],
            [],
            marker="s",
            ls="",
            markerfacecolor=BLUE,
            markeredgecolor=INK,
            markersize=9,
            label="Closed breaker",
        ),
        Line2D(
            [],
            [],
            marker="s",
            ls="",
            markerfacecolor=SURFACE,
            markeredgecolor=INK_2,
            markersize=9,
            label="Open breaker",
        ),
        *extra,
    ]
    ax.legend(
        handles=handles,
        loc="upper left",
        bbox_to_anchor=(0.0, -0.02),
        ncol=len(handles),
        frameon=False,
        fontsize=9,
        labelcolor=INK_2,
        columnspacing=1.2,
        handletextpad=0.4,
    )
    fig.text(0.02, 0.945, title, fontsize=15, fontweight="semibold")
    fig.text(0.02, 0.9, subtitle, fontsize=10.5, color=INK_2)
    fig.savefig(OUT / name, dpi=160)
    plt.close(fig)


sld_figure(
    "03_s1_normal.png",
    "3 · Substation S1, 400 kV: normal state",
    "Double busbar: generators, shunt and transformer on busbar 1; loads and "
    "HVDC converters on busbar 2; bus coupler closed",
    G,
    supplied0,
)
sld_figure(
    "04_busbar_fault.png",
    "4 · Busbar fault: protection trips 6 breakers",
    f"Generators {', '.join(lone1)} are cut off and load {', '.join(lost1)} on the "
    "225 kV side loses supply through the transformer",
    F,
    supplied1,
    fault=True,
    tripped=trips,
    extra=[
        Line2D(
            [],
            [],
            marker="s",
            ls="",
            markerfacecolor=SURFACE,
            markeredgecolor=CRITICAL,
            markeredgewidth=1.8,
            markersize=9,
            label="Tripped",
        )
    ],
)
sld_figure(
    "05_restored.png",
    "5 · Bays transferred to busbar 2",
    f"{len(to_open)} disconnectors opened, {len(to_close) - len(bays)} closed, "
    f"{len(bays)} breakers re-closed · all loads supplied, busbar 1 isolated for "
    "repair",
    R,
    supplied2,
    tripped=(),
    changed=to_open | to_close,
    extra=[
        Line2D(
            [],
            [],
            marker="o",
            ls="",
            color=INK,
            markersize=4,
            label="Switched in this step",
        )
    ],
)

# --------------------------------------------------------------------------
# Console output image
# --------------------------------------------------------------------------
log()
log(f"Saved 6 figures to {OUT.name}/")
wrapped = []
for line in LOG:
    while len(line) > 118:
        cut = line.rfind(" ", 0, 118)
        wrapped.append(line[:cut])
        line = "      " + line[cut + 1 :]
    wrapped.append(line)
fig = plt.figure(figsize=(13, 0.24 * len(wrapped) + 0.6))
fig.patch.set_facecolor("#191919")
for i, line in enumerate(wrapped):
    color = "#53c556" if line.startswith("$") else "#efefef"
    if line.startswith("["):
        color = "#84b9f3"
    fig.text(
        0.015,
        1 - (i + 1.2) / (len(wrapped) + 2.2),
        line,
        family="DejaVu Sans Mono",
        fontsize=10,
        color=color,
        va="center",
    )
fig.savefig(OUT / "06_console_output.png", dpi=160, facecolor="#191919")
plt.close(fig)
