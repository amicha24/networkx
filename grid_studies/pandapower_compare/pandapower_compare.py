"""Compare the networkx distribution-grid functions with pandapower.

Grid: pandapower's MV Oberrhein network (two 110/20 kV substations, 177
MV buses, 181 cable/overhead sections, 6 normally-open tie switches).

1. Topology: networkx.section_contingencies against pandapower.topology,
   section by section (interrupted buses and restoring ties), with timing.
2. Power flow: every restoration that topology allows is run as an AC load
   flow in pandapower, for a high-load and a high-PV scenario, and checked
   against voltage (0.9-1.1 pu) and loading (100 %) limits.

Writes results.json and PNG figures to the output directory given as the
first argument (default out/).
"""

import json
import sys
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

import pandapower as pp  # noqa: E402
import pandapower.networks as pn  # noqa: E402
import pandapower.topology as top  # noqa: E402

import networkx as nx  # noqa: E402

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "out")
OUT.mkdir(parents=True, exist_ok=True)
V_MIN, V_MAX, LOAD_MAX = 0.90, 1.10, 100.0

LOG = []


def log(line=""):
    print(line)
    LOG.append(line)


# --------------------------------------------------------------------------
# Build the networkx graph from the pandapower net
# --------------------------------------------------------------------------
def to_graph(net):
    """MV part of a pandapower net as a status graph for distribution_grids.

    Nodes are MV buses; edges are lines, with status "open" when a line
    switch is open or the line is out of service. Sources are the MV
    busbars fed by the HV/MV transformers.
    """
    mv = set(net.bus.index[net.bus.vn_kv < 50])
    open_lines = set(net.switch.element[(net.switch.et == "l") & ~net.switch.closed])
    G = nx.Graph()
    G.add_nodes_from(mv)
    for i, row in net.line.iterrows():
        status = "open" if i in open_lines or not row.in_service else "closed"
        G.add_edge(
            row.from_bus, row.to_bus, line=i, status=status, length=row.length_km
        )
    G.graph["substation"] = sorted(net.trafo.lv_bus)
    return G


def line_switches(net, line):
    return net.switch.index[(net.switch.et == "l") & (net.switch.element == line)]


net = pn.mv_oberrhein(scenario="load")
G = to_graph(net)
sources = G.graph["substation"]
ties = [(u, v) for u, v, s in G.edges(data="status") if s == "open"]
heads = nx.trace_feeders(G)

log("$ python pandapower_compare.py")
log(
    f"[1] pandapower {pp.__version__} · MV Oberrhein: {len(net.bus)} buses, "
    f"{len(net.line)} lines, {len(net.switch)} switches, {len(net.load)} loads, "
    f"{len(net.sgen)} PV units"
)
log(
    f"    to_graph(net)      -> {G.number_of_nodes()} MV buses, "
    f"{G.number_of_edges()} sections, {len(ties)} open ties, sources {sources}"
)
log(
    f"    is_radial          -> {nx.is_radial(G)}   "
    f"(pandapower: create_nxgraph is a forest -> "
    f"{nx.is_forest(nx.Graph(top.create_nxgraph(net)))})"
)
log(
    f"    trace_feeders      -> {len(set(heads.values()))} feeders from "
    f"{len(sources)} substations"
)

# --------------------------------------------------------------------------
# 2. Topology comparison
# --------------------------------------------------------------------------
t0 = time.perf_counter()
cont = nx.section_contingencies(G)
t_nx = time.perf_counter() - t0


def pp_unsupplied(net):
    return set(top.unsupplied_buses(net))


base_unsupplied = pp_unsupplied(net)
t0 = time.perf_counter()
pp_interrupted = {}
for u, v in cont:
    line = G.edges[u, v]["line"]
    net.line.at[line, "in_service"] = False
    pp_interrupted[(u, v)] = pp_unsupplied(net) - base_unsupplied
    net.line.at[line, "in_service"] = True
t_pp_int = time.perf_counter() - t0

t0 = time.perf_counter()
pp_restored = {}
for u, v in cont:
    line = G.edges[u, v]["line"]
    net.line.at[line, "in_service"] = False
    ok = []
    for a, b in ties:
        sw = line_switches(net, G.edges[a, b]["line"])
        before = net.switch.loc[sw, "closed"].copy()
        net.switch.loc[sw, "closed"] = True
        if not (pp_unsupplied(net) - base_unsupplied):
            ok.append((a, b))
        net.switch.loc[sw, "closed"] = before
    pp_restored[(u, v)] = ok
    net.line.at[line, "in_service"] = True
t_pp_tie = time.perf_counter() - t0

same_int = sum(cont[s]["interrupted"] == pp_interrupted[s] for s in cont)
same_tie = sum(
    {frozenset(t) for t in cont[s]["restored_by"]}
    == {frozenset(t) for t in pp_restored[s]}
    for s in cont
)
restorable = [s for s, r in cont.items() if r["restored_by"]]
pairs = sum(len(cont[s]["restored_by"]) for s in restorable)
log()
log("[2] Topology: networkx.section_contingencies vs pandapower.topology")
log(f"    interrupted buses  -> identical for {same_int}/{len(cont)} sections")
log(
    f"    restoring ties     -> identical for {same_tie}/{len(cont)} sections "
    f"({len(ties) * len(cont)} tie checks in pandapower)"
)
log(
    f"    runtime            -> networkx {t_nx * 1000:.1f} ms (one call) · "
    f"pandapower {t_pp_int:.2f} s interrupted + {t_pp_tie:.2f} s ties"
)
log(
    f"    N-1 by topology    -> {len(restorable)} of {len(cont)} sections restorable "
    f"by a tie ({pairs} section-tie pairs), {len(cont) - len(restorable)} not"
)


# --------------------------------------------------------------------------
# 3. Power-flow check of every topological restoration
# --------------------------------------------------------------------------
def flow_case(net, line, tie_line):
    sw = line_switches(net, tie_line)
    before = net.switch.loc[sw, "closed"].copy()
    net.line.at[line, "in_service"] = False
    net.switch.loc[sw, "closed"] = True
    try:
        pp.runpp(net, numba=True)
        mv = net.res_bus.vm_pu[net.bus.vn_kv < 50].dropna()
        res = {
            "converged": True,
            "v_min": mv.min(),
            "v_max": mv.max(),
            "line_max": net.res_line.loading_percent.max(),
            "trafo_max": net.res_trafo.loading_percent.max(),
            "vm": net.res_bus.vm_pu.copy(),
            "line_loading": net.res_line.loading_percent.copy(),
        }
    except pp.LoadflowNotConverged:
        res = {"converged": False}
    net.line.at[line, "in_service"] = True
    net.switch.loc[sw, "closed"] = before
    return res


def verdict(r):
    if not r["converged"]:
        return "no convergence"
    issues = []
    if r["v_min"] < V_MIN:
        issues.append("undervoltage")
    if r["v_max"] > V_MAX:
        issues.append("overvoltage")
    if r["line_max"] > LOAD_MAX:
        issues.append("line overload")
    if r["trafo_max"] > LOAD_MAX:
        issues.append("transformer overload")
    return ", ".join(issues) or "ok"


results = {}
for scenario in ("load", "generation"):
    n = pn.mv_oberrhein(scenario=scenario)
    pp.runpp(n, numba=True)
    base = {
        "v_min": n.res_bus.vm_pu.min(),
        "line_max": n.res_line.loading_percent.max(),
        "trafo_max": n.res_trafo.loading_percent.max(),
    }
    t0 = time.perf_counter()
    for s in restorable:
        for tie in cont[s]["restored_by"]:
            r = flow_case(n, G.edges[s]["line"], G.edges[tie]["line"])
            results[(scenario, s, tie)] = r
    elapsed = time.perf_counter() - t0
    rows = [(s, t, r) for (sc, s, t), r in results.items() if sc == scenario]
    ok_pairs = [x for x in rows if verdict(x[2]) == "ok"]
    ok_sections = {s for s, _, r in rows if verdict(r) == "ok"}
    log()
    log(
        f"[3] Power flow, '{scenario}' scenario (base: v_min {base['v_min']:.3f} pu, "
        f"lines <= {base['line_max']:.0f} %, transformers <= {base['trafo_max']:.0f} %)"
    )
    log(
        f"    {len(rows)} restorations run in {elapsed:.1f} s -> {len(ok_pairs)} within limits"
    )
    counts = {}
    for _, _, r in rows:
        counts[verdict(r)] = counts.get(verdict(r), 0) + 1
    for k, c in sorted(counts.items(), key=lambda x: -x[1]):
        log(f"      {k:<34} {c}")
    log(
        f"    sections restorable in practice -> {len(ok_sections)} of "
        f"{len(restorable)} that topology says are restorable"
    )

# --------------------------------------------------------------------------
# Save results for the figures
# --------------------------------------------------------------------------
records = []
for (scenario, s, t), r in results.items():
    rec = {
        "scenario": scenario,
        "section": [int(x) for x in s],
        "tie": [int(x) for x in t],
        "verdict": verdict(r),
        "interrupted": len(cont[s]["interrupted"]),
    }
    if r["converged"]:
        rec.update(
            {k: float(r[k]) for k in ("v_min", "v_max", "line_max", "trafo_max")}
        )
    records.append(rec)
(OUT / "results.json").write_text(
    json.dumps(
        {
            "records": records,
            "timing": {"nx": t_nx, "pp_interrupted": t_pp_int, "pp_ties": t_pp_tie},
            "agreement": {
                "interrupted": same_int,
                "ties": same_tie,
                "sections": len(cont),
            },
            "log": LOG,
        },
        indent=1,
    )
)

# ==========================================================================
# Figures
# ==========================================================================
import matplotlib.font_manager as fm  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, Normalize  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

INK, INK_2, GRID_C, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
BLUE, ORANGE, CRITICAL, SURFACE = "#257de0", "#f47230", "#dc3c3d", "#ffffff"
GREY = "#b0b0b0"
# Inter if installed, else matplotlib's default font (avoids a warning per text).
FONT = (
    "Inter" if any(f.name == "Inter" for f in fm.fontManager.ttflist) else "DejaVu Sans"
)
plt.rcParams.update({"font.family": FONT, "font.size": 10, "text.color": INK})

bus_xy = {
    i: json.loads(g)["coordinates"]
    for i, g in net.bus.geo.items()
    if isinstance(g, str)
}
line_xy = {
    i: json.loads(g)["coordinates"]
    for i, g in net.line.geo.items()
    if isinstance(g, str)
}
source_of = {}
for bus, head in heads.items():
    source_of[bus] = next(s for s in sources if G.has_edge(s, head))
for s in sources:
    source_of[s] = s
SUB_COLOR = {sources[0]: BLUE, sources[1]: ORANGE}
SUB_NAME = {sources[0]: "Substation A", sources[1]: "Substation B"}


def draw_lines(ax, line_color, line_width=None, dashed=()):
    for i, coords in line_xy.items():
        xs, ys = zip(*coords)
        ax.plot(
            xs,
            ys,
            color=line_color(i),
            lw=(line_width or (lambda i: 1.6))(i),
            ls=(0, (3, 2)) if i in dashed else "-",
            solid_capstyle="round",
            zorder=2 if i not in dashed else 1,
        )


def finish_map(ax):
    ax.set_aspect(1 / 0.66)  # rough lon/lat aspect at 48 degrees north
    ax.axis("off")


def title(fig, t, sub):
    fig.text(0.02, 0.955, t, fontsize=15, fontweight="semibold")
    fig.text(0.02, 0.915, sub, fontsize=10.5, color=INK_2)


tie_lines = {G.edges[t]["line"] for t in ties}

# Figure 1: the grid as converted, coloured by supplying substation.
fig, ax = plt.subplots(figsize=(11, 9))
fig.subplots_adjust(left=0.02, right=0.98, top=0.88, bottom=0.07)


def by_substation(i):
    if i in tie_lines:
        return INK_2
    return SUB_COLOR[source_of[net.line.from_bus[i]]]


draw_lines(ax, by_substation, dashed=tie_lines)
for s in sources:
    x, y = bus_xy[s]
    ax.scatter(
        x, y, marker="s", s=150, color=INK, zorder=4, edgecolor=SURFACE, linewidth=1.5
    )
    ax.annotate(
        SUB_NAME[s],
        (x, y),
        xytext=(9, 6),
        textcoords="offset points",
        fontweight="semibold",
        fontsize=10,
    )
finish_map(ax)
ax.legend(
    handles=[
        Line2D([], [], color=BLUE, lw=2, label="Fed from substation A"),
        Line2D([], [], color=ORANGE, lw=2, label="Fed from substation B"),
        Line2D([], [], color=INK_2, lw=1.6, ls=(0, (3, 2)), label="Open tie switch"),
        Line2D(
            [],
            [],
            marker="s",
            ls="",
            color=INK,
            markersize=9,
            label="110/20 kV substation",
        ),
    ],
    loc="upper left",
    bbox_to_anchor=(0, 0),
    ncol=4,
    frameon=False,
    fontsize=9,
    labelcolor=INK_2,
)
title(
    fig,
    "1 · pandapower MV Oberrhein, read into networkx",
    f"{G.number_of_nodes()} MV buses, {G.number_of_edges()} sections, "
    f"{len(ties)} open ties · radial in both networkx and pandapower.topology · "
    f"{len(set(heads.values()))} feeders",
)
fig.savefig(OUT / "01_oberrhein_grid.png", dpi=160)
plt.close(fig)

# Figure 2: agreement and runtime.
fig, ax = plt.subplots(figsize=(11, 5.4))
fig.subplots_adjust(left=0.36, right=0.93, top=0.74, bottom=0.15)
bars = [
    (
        "networkx.section_contingencies\n(interrupted buses and ties, one call)",
        t_nx,
        BLUE,
    ),
    (
        f"pandapower.topology loop\n(interrupted buses, {len(cont)} cases)",
        t_pp_int,
        GREY,
    ),
    (
        f"pandapower.topology loop\n(restoring ties, {len(ties) * len(cont):,} cases)",
        t_pp_tie,
        GREY,
    ),
]
for i, (lab, t, c) in enumerate(bars[::-1]):
    ax.barh(i, t, height=0.55, color=c, zorder=2)
    ax.text(
        t * 1.15,
        i,
        f"{t * 1000:.1f} ms" if t < 1 else f"{t:.2f} s",
        va="center",
        fontsize=9.5,
    )
ax.set_yticks(range(3), [b[0] for b in bars[::-1]], fontsize=9.5)
ax.set_xscale("log")
ax.set_xlim(t_nx / 3, t_pp_tie * 4)
ax.tick_params(axis="y", length=0, colors=INK)
ax.tick_params(axis="x", colors=INK_2)
ax.xaxis.grid(True, color=GRID_C, lw=0.8, zorder=0)
for sd in ("top", "right", "left"):
    ax.spines[sd].set_visible(False)
ax.spines["bottom"].set_color(AXIS)
ax.set_xlabel("Runtime, seconds (log scale)", color=INK_2)
title(
    fig,
    "2 · Same N-1 answers, one pass instead of re-tracing every case",
    f"Interrupted buses identical for {same_int}/{len(cont)} sections, restoring "
    f"ties identical for {same_tie}/{len(cont)} · pandapower re-traces the grid "
    "for each case",
)
fig.savefig(OUT / "02_topology_agreement.png", dpi=160)
plt.close(fig)

# Figure 3: power-flow outcome of every topological restoration.
fig, axes = plt.subplots(1, 2, figsize=(13, 6.2), sharex=True)
fig.subplots_adjust(left=0.07, right=0.98, top=0.78, bottom=0.12, wspace=0.18)
for ax, scenario, vkey, vlim, vlabel in (
    (axes[0], "load", "v_min", V_MIN, "Lowest bus voltage (pu)"),
    (axes[1], "generation", "v_max", V_MAX, "Highest bus voltage (pu)"),
):
    rows = [r for r in records if r["scenario"] == scenario and "v_min" in r]
    worst = [max(r["line_max"], r["trafo_max"]) for r in rows]
    ok = [r["verdict"] == "ok" for r in rows]
    for flag, color, label in (
        (True, GREY, "Within limits"),
        (False, CRITICAL, "Violates a limit"),
    ):
        xs = [w for w, o in zip(worst, ok) if o == flag]
        ys = [r[vkey] for r, o in zip(rows, ok) if o == flag]
        ax.scatter(
            xs,
            ys,
            s=34,
            color=color,
            alpha=0.8,
            edgecolor=SURFACE,
            linewidth=0.6,
            label=f"{label} ({len(xs)})",
            zorder=3,
        )
    ax.axvline(LOAD_MAX, color=INK_2, lw=1, ls=(0, (4, 3)), zorder=2)
    ax.axhline(vlim, color=INK_2, lw=1, ls=(0, (4, 3)), zorder=2)
    ax.text(
        LOAD_MAX,
        ax.get_ylim()[1],
        " 100 % loading",
        va="top",
        fontsize=8.5,
        color=INK_2,
    )
    ax.annotate(
        f"{vlim:.2f} pu limit",
        (ax.get_xlim()[0], vlim),
        xytext=(4, 4),
        textcoords="offset points",
        fontsize=8.5,
        color=INK_2,
    )
    ax.set_title(f"'{scenario}' scenario", loc="left", fontsize=11, color=INK)
    ax.set_ylabel(vlabel, color=INK_2)
    ax.set_xlabel("Highest line or transformer loading (%)", color=INK_2)
    ax.grid(True, color=GRID_C, lw=0.8, zorder=0)
    for sd in ("top", "right"):
        ax.spines[sd].set_visible(False)
    for sd in ("left", "bottom"):
        ax.spines[sd].set_color(AXIS)
    ax.tick_params(colors=INK_2, length=0)
    ax.legend(
        loc="lower left" if scenario == "load" else "center right",
        frameon=False,
        fontsize=9,
        labelcolor=INK_2,
    )
load_ok = sum(r["verdict"] == "ok" for r in records if r["scenario"] == "load")
load_n = sum(r["scenario"] == "load" for r in records)
load_secs = {
    tuple(r["section"])
    for r in records
    if r["scenario"] == "load" and r["verdict"] == "ok"
}
gen_bad = sum(r["verdict"] != "ok" for r in records if r["scenario"] == "generation")
gen_text = (
    "at high PV all pass" if not gen_bad else f"at high PV {gen_bad} break a limit"
)
title(
    fig,
    "3 · Topology says restorable; the load flow says it depends on the load",
    f"Each dot: one faulted section restored through one tie ({load_n} cases) · "
    f"at high load {load_n - load_ok} cases break a limit and only "
    f"{len(load_secs)} of {len(restorable)} sections keep a usable tie · "
    f"{gen_text}",
)
fig.savefig(OUT / "03_powerflow_check.png", dpi=160)
plt.close(fig)

# Figure 4: the worst restoration in the load scenario, on the map.
worst_key = min(
    (k for k, r in results.items() if k[0] == "load" and r["converged"]),
    key=lambda k: results[k]["v_min"],
)
_, w_sec, w_tie = worst_key
w = results[worst_key]
w_line, w_tie_line = G.edges[w_sec]["line"], G.edges[w_tie]["line"]
ramp = LinearSegmentedColormap.from_list(
    "drop", ["#cce3fd", "#84b9f3", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"][::-1]
)
norm = Normalize(vmin=min(0.86, round(w["v_min"] - 0.005, 2)), vmax=1.0)
fig, ax = plt.subplots(figsize=(11, 9))
fig.subplots_adjust(left=0.02, right=0.9, top=0.88, bottom=0.07)
over = set(w["line_loading"].index[w["line_loading"] > LOAD_MAX])


def worst_color(i):
    if i == w_line:
        return GREY
    if i in over:
        return CRITICAL
    if i in tie_lines and i != w_tie_line:
        return AXIS
    return "#8f8f8f"


draw_lines(
    ax,
    worst_color,
    line_width=lambda i: 3.2 if i in over or i == w_tie_line else 1.3,
    dashed=(tie_lines - {w_tie_line}) | {w_line},
)
xs, ys, cs, low = [], [], [], []
for b, (x, y) in bus_xy.items():
    if b not in G:
        continue
    xs.append(x)
    ys.append(y)
    cs.append(w["vm"][b])
    if w["vm"][b] < V_MIN:
        low.append((x, y))
sc = ax.scatter(
    xs, ys, c=cs, cmap=ramp, norm=norm, s=26, zorder=4, edgecolor=SURFACE, linewidth=0.5
)
if low:
    lx, ly = zip(*low)
    ax.scatter(
        lx, ly, s=70, facecolor="none", edgecolor=CRITICAL, linewidth=1.4, zorder=5
    )
fcoords = json.loads(net.line.geo[w_line])["coordinates"]
mx, my = fcoords[len(fcoords) // 2]
ax.scatter(
    mx,
    my,
    marker="X",
    s=200,
    color=CRITICAL,
    edgecolor=SURFACE,
    linewidth=1.5,
    zorder=6,
)
ax.annotate(
    "Faulted section",
    (mx, my),
    xytext=(-12, -2),
    textcoords="offset points",
    fontsize=9.5,
    fontweight="semibold",
    ha="right",
    va="top",
    bbox={"fc": SURFACE, "ec": "none", "pad": 1.5},
    zorder=7,
)
tcoords = json.loads(net.line.geo[w_tie_line])["coordinates"]
tx, ty = tcoords[len(tcoords) // 2]
ax.annotate(
    "Tie closed",
    (tx, ty),
    xytext=(16, -18),
    textcoords="offset points",
    fontsize=9.5,
    fontweight="semibold",
    zorder=7,
    bbox={"fc": SURFACE, "ec": "none", "pad": 1.5},
    arrowprops={"arrowstyle": "-", "color": INK, "lw": 0.8},
)
for s in sources:
    x, y = bus_xy[s]
    ax.scatter(x, y, marker="s", s=150, color=INK, zorder=6, edgecolor=SURFACE)
    # Centred above the square: to the right, a label can run into the colour bar.
    ax.annotate(
        SUB_NAME[s],
        (x, y),
        xytext=(0, 10),
        textcoords="offset points",
        ha="center",
        va="bottom",
        fontsize=10,
        fontweight="semibold",
        bbox={"fc": SURFACE, "ec": "none", "pad": 1.5},
        zorder=7,
    )
cb = fig.colorbar(sc, ax=ax, fraction=0.03, pad=0.01)
cb.set_label("Bus voltage (pu)", color=INK_2)
cb.outline.set_visible(False)
cb.ax.tick_params(colors=INK_2, length=0)
finish_map(ax)
ax.legend(
    handles=[
        Line2D([], [], color=CRITICAL, lw=3.2, label=f"Line over {LOAD_MAX:.0f} %"),
        Line2D(
            [],
            [],
            marker="o",
            ls="",
            markerfacecolor="none",
            markeredgecolor=CRITICAL,
            markersize=9,
            label=f"Bus below {V_MIN} pu",
        ),
        Line2D([], [], color=INK_2, lw=1.3, ls=(0, (3, 2)), label="Open"),
    ],
    loc="upper left",
    bbox_to_anchor=(0, 0),
    ncol=3,
    frameon=False,
    fontsize=9,
    labelcolor=INK_2,
)
back = next(b for b in w_tie if b not in cont[w_sec]["interrupted"])
same_sub = source_of[back] == source_of[w_sec[1]]
where = (
    "another feeder of the same substation"
    if same_sub
    else "a feeder of the other substation"
)
title(
    fig,
    f"4 · Worst case at high load: section {w_sec[0]}-{w_sec[1]} restored "
    f"via tie {w_tie[0]}-{w_tie[1]}",
    f"{len(cont[w_sec]['interrupted'])} buses moved onto {where} · lowest "
    f"voltage {w['v_min']:.3f} pu · {len(over)} lines above 100 % · transformer at "
    f"{w['trafo_max']:.0f} %",
)
fig.savefig(OUT / "04_worst_case.png", dpi=160)
plt.close(fig)

# Console output image.
log()
log(f"Saved 5 figures to {OUT.name}/")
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
fig.savefig(OUT / "05_console_output.png", dpi=160, facecolor="#191919")
plt.close(fig)
