"""Stylised replay of the 28 April 2025 Iberian blackout mechanism.

pandapower: quasi-static AC load flows of a stylised 400 kV Iberian model
(iberia_model.py) through the overvoltage cascade, the separation from
France and the island frequency collapse, and the same event with the
Expert Panel's recommendations applied.

networkx (amicha24/networkx branches): the model is exported to CGMES and
read back with nx.read_cgmes including the HVDC link (DC side), and the
cascade is analysed as a directed trip-propagation graph with the
attack-path functions (cheapest path, choke points, defense_cut); the cut
is then checked in pandapower.

The grid is NOT the real Iberian system; see iberia_model.py.
"""

import copy
import json
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

import iberia_cgmes  # noqa: E402
import iberia_model as im  # noqa: E402
import numpy as np  # noqa: E402
import pandapower as pp  # noqa: E402

import networkx as nx  # noqa: E402

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "out")
OUT.mkdir(parents=True, exist_ok=True)
SEPARATION_MW = 2500  # report: over 2.5 GW lost before loss of synchronism
LOG = []


def log(line=""):
    print(line)
    LOG.append(line)


def kv(net, name, b):
    return float(net.res_bus.vm_pu[b[name]] * net.bus.vn_kv[b[name]])


SPAIN = [
    "Catalonia",
    "Aragon",
    "Basque",
    "Castilla",
    "Galicia",
    "Madrid",
    "Extremadura",
    "Seville",
    "Granada",
    "Murcia",
    "Valencia",
    "Morocco link",
]


def max_kv(net, b):
    name = max(SPAIN, key=lambda n: kv(net, n, b))
    return kv(net, name, b), name


def apply_event(net):
    """12:32:40 - renewable output drop in the south and distributed PV loss."""
    south = net.sgen.index[
        net.sgen.group.isin(
            ["Seville PV", "Granada PV 400 kV", "Extremadura PV", "Murcia PV"]
        )
    ]
    share = net.sgen.p_mw[south] / net.sgen.p_mw[south].sum()
    net.sgen.loc[south, "p_mw"] -= 500 * share
    mad = net.sgen.index[net.sgen.name == "Madrid rooftop PV"]
    net.sgen.loc[mad, "p_mw"] -= 208
    # fixed power factor: absorption follows output (solve() resets it)


def renewables(net):
    return net.sgen[~net.sgen.type.isin(["pinned", "hvdc"]) & net.sgen.in_service]


def violations(net):
    r = renewables(net)
    v = net.res_bus.vm_pu.loc[r.measure_bus.astype(int)].to_numpy()
    over = v - r.trip_pu.to_numpy()
    return {i: o for i, o in zip(r.index, over) if o > 0}


def auto_reactors(net):
    """Automatic shunt reactor control: switch in when the bus exceeds 1.05 pu."""
    switched = False
    for r in net.shunt.index[~net.shunt.in_service]:
        if net.res_bus.vm_pu[net.shunt.bus[r]] > 1.05:
            net.shunt.at[r, "in_service"] = True
            switched = True
    return switched


def rsolve(net, qv=None, auto=False):
    im.solve(net, qv_droop=qv)
    while auto and auto_reactors(net):
        im.solve(net, qv_droop=qv)


def cascade(net, b, qv=None, stop_mw=SEPARATION_MW, auto=False):
    """Trip the most violated protection one at a time until stable or the
    lost generation reaches stop_mw. Returns the list of steps."""
    steps, lost = [], 0.0
    cascade.last_ok = copy.deepcopy(net)
    while True:
        over = violations(net)
        if not over:
            return steps, lost, "stable"
        i = max(over, key=over.get)
        mw = float(net.sgen.p_mw[i])
        net.sgen.at[i, "in_service"] = False
        lost += mw
        try:
            rsolve(net, qv, auto)
            vmax, where = max_kv(net, b)
        except (im.VoltageRunaway, pp.LoadflowNotConverged, RuntimeError):
            steps.append(
                {
                    "device": net.sgen.name[i],
                    "mw": mw,
                    "lost": lost,
                    "kv": float("nan"),
                    "where": "runaway",
                }
            )
            return steps, lost, "runaway"
        steps.append(
            {
                "device": net.sgen.name[i],
                "mw": mw,
                "lost": lost,
                "kv": vmax,
                "where": where,
            }
        )
        cascade.last_ok = copy.deepcopy(net)
        if lost >= stop_mw:
            return steps, lost, "separation"


# ==========================================================================
# 1. Model, base case, CGMES round trip
# ==========================================================================
net, b = im.build()
im.solve(net)
base_kv, base_where = max_kv(net, b)
ext = net.res_ext_grid.p_mw.iloc[0]
log("$ python iberia_blackout.py")
log("[1] Stylised Iberian 400 kV model (illustrative values, not the real grid)")
log(
    f"    {len(im.NODES)} regional nodes, {len(im.LINES)} corridors, demand "
    f"{sum(im.LOADS.values()) / 1000:.1f} GW, renewables {renewables(net).p_mw.sum() / 1000:.1f} GW "
    f"in fixed power factor, {len(im.SYNC)} synchronous units in voltage control"
)
log(
    f"    12:32:00 base       -> highest Spanish 400 kV voltage {base_kv:.0f} kV "
    f"({base_where}); export to France {-(ext + 990):.0f} MW AC + "
    f"{im.HVDC_EXPORT_MW} MW HVDC"
)
q = im.unit_q(net)
log(
    "    synchronous units  -> "
    + ", ".join(
        f"{k.split()[0]} {v[0]:.0f} Mvar{' (at limit)' if v[1] == 'limit' else ''}"
        for k, v in q.items()
    )
)

cg_dir = OUT / "cgmes"
cg_dir.mkdir(exist_ok=True)
iberia_cgmes.export_cgmes(net, cg_dir / "iberia")
CG = nx.read_cgmes(cg_dir)
CG_ac = nx.read_cgmes(cg_dir, include_dc=False)
name_of = nx.get_node_attributes(CG, "name")
dc_nodes = [n for n, d in CG.nodes(data=True) if d.get("dc")]
log(
    f"    CGMES export + nx.read_cgmes -> {CG.number_of_nodes()} nodes "
    f"({len(dc_nodes)} DC), {CG.number_of_edges()} edges incl. HVDC INELFE"
)

# ==========================================================================
# 2-3. Event and cascade, as on the day and with the recommendations
# ==========================================================================
day = copy.deepcopy(net)
apply_event(day)
im.solve(day)
ev_kv, ev_where = max_kv(day, b)
post_event = copy.deepcopy(day)
log()
log(
    "[2] 12:32:40 southern renewables -500 MW, distributed PV -208 MW (fixed power factor)"
)
log(
    f"    highest voltage    -> {ev_kv:.0f} kV ({ev_where}); Spanish units at their "
    "absorption limits: "
    + ", ".join(k.split()[0] for k, v in im.unit_q(day).items() if v[1] == "limit")
)
steps, lost, outcome = cascade(day, b)
last_ok = cascade.last_ok
log()
log("[3] Overvoltage cascade (one protection operation per step)")
for k, s in enumerate(steps, 1):
    log(
        f"    trip {k}: {s['device']:<52} {s['mw']:>5.0f} MW  lost {s['lost']:>5.0f} MW  "
        f"max {s['kv']:.0f} kV ({s['where']})"
    )
log(f"    outcome            -> {outcome} after {lost:.0f} MW lost")
# With no operating point left, every plant already above its setting at
# the last operating point trips in the same wave (12:33:17-18 on the day).
ac_import = float(last_ok.res_ext_grid.p_mw.iloc[0]) + 0.99 * im.HVDC_EXPORT_MW
wave = list(violations(last_ok)) if outcome == "runaway" else []
runaway_mw = float(last_ok.sgen.p_mw[wave].sum())
log(
    f"    12:33:17 wave      -> no operating point after trip {len(steps)}: "
    f"{len(wave)} plants above their settings trip together, {runaway_mw:.0f} MW "
    f"(total lost {steps[-2]['lost'] + runaway_mw if len(steps) > 1 else runaway_mw:.0f} MW)"
)

# Recommendations: renewables in dynamic voltage control (Q(V)), shunt
# reactors switched automatically, Spanish units delivering their reference.
QV = 8.0
rec = copy.deepcopy(net)
for g in rec.gen.index:
    rec.gen.at[g, "q_lo"] = im.SYNC_FULL_Q_LO.get(
        rec.gen.at[g, "name"], rec.gen.at[g, "q_lo"]
    )
rsolve(rec, QV, auto=True)
rec_base_kv, _ = max_kv(rec, b)
apply_event(rec)
rsolve(rec, QV, auto=True)
rec_ev_kv, rec_ev_where = max_kv(rec, b)
rec_steps, rec_lost, rec_outcome = cascade(rec, b, qv=QV, auto=True)
log()
log("[4] Same event with the Expert Panel's recommendations")
log(
    "    renewables in Q(V) control, shunt reactors switched automatically above 420 kV, "
    "Spanish units meeting their reactive reference"
)
log(
    f"    highest voltage    -> base {rec_base_kv:.0f} kV, after event {rec_ev_kv:.0f} kV "
    f"({rec_ev_where}); outcome {rec_outcome}, {rec_lost:.0f} MW lost"
)

# ==========================================================================
# 5. Separation (networkx on the CGMES graph) and island frequency
# ==========================================================================
ties = [
    (u, v, k)
    for u, v, k, d in CG.edges(keys=True, data=True)
    if d["kind"] == "ACLineSegment" and "France" in (name_of.get(u), name_of.get(v))
]
H = CG.copy()
H.remove_edges_from(ties)
H_ac = CG_ac.copy()
H_ac.remove_edges_from([(u, v, k) for u, v, k in ties if CG_ac.has_edge(u, v, k)])
hvdc = [
    (u, v, k)
    for u, v, k, d in CG.edges(keys=True, data=True)
    if d["kind"] == "DCLineSegment"
]
H2 = H.copy()
H2.remove_edges_from(hvdc)
log()
log("[5] 12:33:21 AC ties to France trip (out-of-step); nx.read_cgmes graph:")
log(
    f"    AC ties open       -> {nx.number_connected_components(H)} component with the DC side "
    f"(HVDC still joins Spain and France), {nx.number_connected_components(H_ac)} "
    "without it"
)
log(
    f"    12:33:24 HVDC open -> {nx.number_connected_components(H2)} components: "
    "Iberia is an island"
)

sync_mva = {
    "Almaraz nuclear": (2200, 5.0),
    "Valencia CCGT": (700, 5.0),
    "Seville CCGT": (450, 5.0),
    "Lisbon CCGT": (800, 5.0),
    "Douro hydro": (900, 3.0),
}
ek = sum(s * h for s, h in sync_mva.values())  # MWs
load0 = float(day.load.p_mw[~day.load.name.str.startswith("HVDC")].sum())

island = copy.deepcopy(last_ok)
island.sgen.loc[wave, "in_service"] = False
island.line.loc[
    island.line.name.isin(
        [f"{a} - {c}" for a, c, *_ in im.LINES if a == "France" or c == "France"]
    ),
    "in_service",
] = False
island.sgen = island.sgen[island.sgen.type != "pinned"]
island.gen["in_service"] = True
island.gen["slack"] = island.gen.name == "Douro hydro"


def island_flow():
    try:
        im.solve(island)
        return True
    except Exception:  # noqa: BLE001
        return False


dt, t, f = 0.01, 0.0, 50.0
deficit = ac_import + runaway_mw + im.HVDC_EXPORT_MW  # HVDC keeps exporting
deficit0 = deficit
morocco_mw = im.LOADS["Morocco link"]
stages = [49.0, 48.8, 48.6, 48.4, 48.2, 48.0]
shed_frac, pv_in_shed = 0.075, 0.30
trace, events = [], []
stage_done, morocco_on, hvdc_on = 0, True, True
shed_total, ov_trips = 0.0, 0.0
log()
log(
    f"[6] Island frequency: deficit at separation {deficit0:.0f} MW (AC import "
    f"{ac_import:.0f} MW + {runaway_mw:.0f} MW tripped in the wave + HVDC export "
    f"{im.HVDC_EXPORT_MW} MW), "
    f"kinetic energy {ek / 1000:.1f} GWs"
)
while t < 8.0:
    load_damp = 0.02 * load0 * (f - 50.0)  # 2 % of load per Hz
    dP = -deficit - load_damp
    f += dt * 50.0 * dP / (2 * ek)
    t += dt
    if hvdc_on and t >= 3.0:
        hvdc_on = False
        deficit -= im.HVDC_EXPORT_MW
        events.append((t, f, "HVDC severed"))
    if morocco_on and f < 49.5:
        morocco_on = False
        deficit -= morocco_mw
        events.append((t, f, "Morocco link trips"))
    while stage_done < len(stages) and f < stages[stage_done]:
        shed = shed_frac * load0
        lost_pv = pv_in_shed * shed
        deficit -= shed - lost_pv
        shed_total += shed
        stage_done += 1
        # Shedding load raises the voltage: re-check overvoltage protection.
        loads = island.load.index[
            ~island.load.name.str.startswith("HVDC")
            & (island.load.name != "Morocco link demand")
        ]
        island.load.loc[loads, "p_mw"] *= (
            1 - shed_frac * load0 / island.load.p_mw[loads].sum()
        )
        island.load.loc[loads, "q_mvar"] = im.LOAD_TAN * island.load.p_mw[loads]
        trips = 0.0
        if island_flow():
            for i in list(violations(island)):
                trips += float(island.sgen.p_mw[i])
                island.sgen.at[i, "in_service"] = False
            if trips:
                island_flow()
        ov_trips += trips
        deficit += trips
        events.append(
            (
                t,
                f,
                f"UFLS stage {stage_done}: shed {shed:.0f} MW"
                + (f", overvoltage trips {trips:.0f} MW" if trips else ""),
            )
        )
    trace.append((t, f, shed_total))
    if f < 47.5:
        events.append((t, f, "generators trip on underfrequency: blackout"))
        break
for t_, f_, e in events:
    log(f"    t+{t_:4.2f} s  {f_:6.2f} Hz  {e}")
collapse_t = next((t_ for t_, _, e in events if "blackout" in e), None)
log(
    f"    outcome            -> {'blackout' if collapse_t else 'frequency held'}"
    + (f" {collapse_t:.1f} s after separation" if collapse_t else "")
)

# ==========================================================================
# 7. The cascade as a directed graph: networkx attack-path functions
# ==========================================================================
devices = renewables(post_event)
T = nx.DiGraph()
T.add_node("Event", label="Renewable drop 12:32:40", fix_cost=float("inf"))
for i in devices.index:
    T.add_node(
        int(i),
        label=post_event.sgen.name[i],
        mw=float(post_event.sgen.p_mw[i]),
        fix_cost=1,
    )
for i in violations(post_event):
    T.add_edge("Event", int(i))
for i in devices.index:
    s = copy.deepcopy(post_event)
    s.sgen.at[i, "in_service"] = False
    try:
        im.solve(s)
    except (im.VoltageRunaway, pp.LoadflowNotConverged, RuntimeError):
        T.add_edge(int(i), "Runaway")
        continue
    for j in violations(s):
        T.add_edge(int(i), int(j))
reach = nx.descendants(T, "Event")
first_hop = set(T.successors("Event"))
targets = sorted(n for n in reach - first_hop if n != "Runaway")
label = nx.get_node_attributes(T, "label")
short = {n: label.get(n, str(n)).split(" (")[0] for n in T}
log()
log(
    f"[7] Trip-propagation graph (edge i -> j: tripping i alone pushes j over its "
    f"setting): {T.number_of_nodes()} nodes, {T.number_of_edges()} edges"
)
log(f"    reachable from the event -> {sorted(short[n] for n in reach)}")
paths = nx.cheapest_attack_paths(T, "Event", targets, weight=None)
for t_ in targets:
    log(
        f"    cheapest_attack_paths -> {short[t_]}: "
        + " -> ".join(short[n] for n in paths[t_]["path"])
    )
chokes = {short[c] for t_ in targets for c in nx.choke_points(T, "Event", t_)}
log(f"    choke_points       -> {sorted(chokes)}")
cost, cut = nx.defense_cut(T, "Event", targets, capacity="fix_cost", on="nodes")
log(
    f"    defense_cut(on='nodes') -> review the protection settings of "
    f"{sorted(short[c] for c in cut)} (cost {cost})"
)
# Check the cut in pandapower: settings raised to the harmonized 440 kV limit.
fix = copy.deepcopy(net)
for c in cut:
    fix.sgen.at[c, "trip_pu"] = 1.10
apply_event(fix)
im.solve(fix)
fix_steps, fix_lost, fix_outcome = cascade(fix, b)
log(
    f"    pandapower check   -> with those settings at 1.10 pu the same event ends "
    f"{fix_outcome}, {fix_lost:.0f} MW lost"
    + (
        f", highest voltage {max_kv(fix, b)[0]:.0f} kV"
        if fix_outcome == "stable"
        else ""
    )
)

json.dump(
    {
        "base_kv": base_kv,
        "event_kv": ev_kv,
        "steps": steps,
        "outcome": outcome,
        "rec": {
            "base_kv": rec_base_kv,
            "event_kv": rec_ev_kv,
            "steps": rec_steps,
            "outcome": rec_outcome,
        },
        "trip_graph": {
            "nodes": {str(n): short[n] for n in T},
            "edges": [[str(u), str(v)] for u, v in T.edges()],
            "reach": [str(n) for n in reach],
            "targets": [str(n) for n in targets],
            "cut": [str(c) for c in cut],
            "chokes": sorted(chokes),
        },
        "fix": {
            "steps": fix_steps,
            "outcome": fix_outcome,
            "cut": [label[c] for c in cut],
            "kv": max_kv(fix, b)[0] if fix_outcome == "stable" else None,
        },
        "trace": trace,
        "events": [(t_, f_, e) for t_, f_, e in events],
        "deficit": deficit,
        "log": LOG,
    },
    open(OUT / "results.json", "w"),
    indent=1,
    default=float,
)


# ==========================================================================
# Figures
# ==========================================================================
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, Normalize  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

INK, INK_2, GRID_C, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
BLUE, ORANGE, AQUA, CRITICAL, SURFACE = (
    "#257de0",
    "#f47230",
    "#00b894",
    "#dc3c3d",
    "#ffffff",
)
GREY = "#b0b0b0"
plt.rcParams.update({"font.family": "Inter", "font.size": 10, "text.color": INK})
POS = dict(im.NODES)
NOTE = (
    "Stylised model with illustrative values, not the real Iberian grid · "
    "event names and times from the ENTSO-E Expert Panel report"
)


def title(fig, t, sub, y=0.955):
    fig.text(0.02, y, t, fontsize=15, fontweight="semibold")
    fig.text(0.02, y - 0.04, sub, fontsize=10.5, color=INK_2)


def footer(fig):
    fig.text(0.02, 0.015, NOTE, fontsize=8.5, color=INK_2)


def style_axes(ax):
    ax.grid(True, color=GRID_C, lw=0.8, zorder=0)
    for sd in ("top", "right"):
        ax.spines[sd].set_visible(False)
    for sd in ("left", "bottom"):
        ax.spines[sd].set_color(AXIS)
    ax.tick_params(colors=INK_2, length=0)


ramp = LinearSegmentedColormap.from_list(
    "kv", ["#cce3fd", "#fbd3bd", "#f18a59", "#dc3c3d", "#8f1d1e"]
)
norm = Normalize(vmin=410, vmax=490)


def draw_map(ax, state, tripped_order, label_kv=True):
    for f_, t_, km, n in im.LINES:
        (x1, y1), (x2, y2) = POS[f_], POS[t_]
        tie = "France" in (f_, t_)
        ax.plot(
            [x1, x2],
            [y1, y2],
            color=INK_2 if tie else AXIS,
            lw=1 + n * 0.8,
            zorder=1,
            solid_capstyle="round",
        )
    (x1, y1), (x2, y2) = POS["Catalonia"], POS["France"]
    ax.plot(
        [x1 + 0.15, x2 + 0.15],
        [y1 + 0.05, y2 + 0.05],
        color=AQUA,
        lw=2,
        ls=(0, (2, 1.5)),
        zorder=1,
    )
    ax.annotate("HVDC", ((x1 + x2) / 2 + 0.3, (y1 + y2) / 2), fontsize=8, color=INK_2)
    for name, (x, y) in POS.items():
        if name == "France":
            ax.scatter(x, y, marker="s", s=180, color=INK, zorder=3)
            ax.annotate(
                "France\n(Continental Europe)",
                (x, y),
                xytext=(0, 12),
                textcoords="offset points",
                fontsize=9,
                ha="center",
                va="bottom",
            )
            continue
        v = kv(state, name, b)
        ax.scatter(
            x,
            y,
            s=260,
            color=ramp(norm(v)),
            edgecolor=INK if v > 435 else SURFACE,
            linewidth=1.4,
            zorder=3,
        )
        if label_kv:
            ax.annotate(
                f"{name}\n{v:.0f} kV",
                (x, y),
                xytext=(0, -15),
                textcoords="offset points",
                ha="center",
                va="top",
                fontsize=8,
                color=INK,
                linespacing=1.1,
            )
    seen, count = {}, {}
    for node, _ in tripped_order:
        count[node] = count.get(node, 0) + 1
    for k, (node, nm) in enumerate(tripped_order, 1):
        x, y = POS[node]
        j = seen.get(node, 0)
        seen[node] = j + 1
        ax.annotate(
            str(k),
            (x, y),
            xytext=((j - (count[node] - 1) / 2) * 14, 17),
            textcoords="offset points",
            fontsize=8,
            color=SURFACE,
            fontweight="semibold",
            ha="center",
            va="center",
            zorder=6,
            bbox={"boxstyle": "circle,pad=0.25", "fc": CRITICAL, "ec": SURFACE},
        )
    ax.set_xlim(-10.2, 4.2)
    ax.set_ylim(35.3, 44.2)
    ax.set_aspect(1 / 0.76)
    ax.axis("off")


group_node = {r[4]: r[0] for r in im.RES}


def node_of_device(dev):
    for grp, node in group_node.items():
        if dev.startswith(grp):
            return node
    return None


# Figure 1: the cascade on the map.
fig, (a1, a2) = plt.subplots(1, 2, figsize=(13, 6.6))
fig.subplots_adjust(left=0.01, right=0.9, top=0.86, bottom=0.1, wspace=0.02)
draw_map(a1, post_event, [])
a1.set_title("12:32:40 · after the renewable drop", loc="left", fontsize=11)
order = [(node_of_device(s["device"]), s["device"]) for s in steps]
draw_map(a2, last_ok, order)
a2.set_title(
    f"Last operating point · after trip {len(steps) - 1}, "
    f"{steps[-2]['lost']:.0f} MW lost",
    loc="left",
    fontsize=11,
)
cax = fig.add_axes([0.915, 0.2, 0.012, 0.5])
cb = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=ramp), cax=cax)
cb.set_label("Bus voltage (kV)", color=INK_2)
cb.outline.set_visible(False)
cb.ax.tick_params(colors=INK_2, length=0)
for lim in (420, 435):
    cb.ax.axhline(lim, color=INK, lw=0.8)
legend_txt = "  ".join(
    f"{k}. {s['device'].split(' (')[0]}" for k, s in enumerate(steps, 1)
)
fig.text(
    0.5,
    0.06,
    "Trips in order: " + legend_txt,
    fontsize=8.5,
    color=INK_2,
    ha="center",
    wrap=True,
)
title(
    fig,
    "1 · The overvoltage cascade in a stylised Iberian 400 kV model",
    f"Spanish units already at their absorption limit · voltage rises from "
    f"{ev_kv:.0f} kV to {steps[-2]['kv']:.0f} kV as each trip removes reactive "
    "absorption · then no operating point is left",
)
footer(fig)
fig.savefig(OUT / "01_cascade_map.png", dpi=160)
plt.close(fig)

# Figure 2: timeline as on the day vs with the recommendations.
labels_x = ["12:32:00\nbase", "12:32:40\nrenewables\n-0.7 GW"] + [
    f"trip {k}\n{s['device'].split(' (')[0].replace(' and thermo-solar', '')}"
    for k, s in enumerate(steps, 1)
]
day_kv = [base_kv, ev_kv] + [s["kv"] for s in steps]
rec_kv = [rec_base_kv, rec_ev_kv]
x = np.arange(len(labels_x))
fig, (ax1, ax2) = plt.subplots(
    2, 1, figsize=(13, 7.6), sharex=True, gridspec_kw={"height_ratios": [1.4, 1]}
)
fig.subplots_adjust(left=0.08, right=0.97, top=0.82, bottom=0.17, hspace=0.12)
ok = [i for i, v in enumerate(day_kv) if v == v]
ax1.plot(
    [x[i] for i in ok],
    [day_kv[i] for i in ok],
    color=CRITICAL,
    lw=2,
    marker="o",
    ms=7,
    zorder=3,
    label="As on the day (model)",
)
ax1.plot(
    x[:2],
    rec_kv,
    color=BLUE,
    lw=2,
    marker="o",
    ms=7,
    zorder=3,
    label="With the recommendations: no trips",
)
ax1.scatter([x[-1]], [ax1.get_ylim()[1]], marker="^", s=90, color=CRITICAL, zorder=4)
ax1.annotate(
    "no operating point\n(voltage runaway)",
    (x[-1], day_kv[ok[-1]]),
    xytext=(0, 18),
    textcoords="offset points",
    ha="center",
    fontsize=8.5,
    color=CRITICAL,
)
for lim, txt in (
    (420, "420 kV normal upper limit (ENTSO-E)"),
    (435, "435 kV Spanish transient limit"),
):
    ax1.axhline(lim, color=INK_2, lw=1, ls=(0, (4, 3)), zorder=2)
    ax1.annotate(
        txt,
        (x[-1], lim),
        xytext=(0, 3),
        textcoords="offset points",
        fontsize=8.5,
        color=INK_2,
        ha="right",
    )
ax1.set_ylabel("Highest Spanish 400 kV voltage (kV)", color=INK_2)
ax1.legend(
    loc="upper left",
    bbox_to_anchor=(0.0, 0.93),
    frameon=False,
    fontsize=9,
    labelcolor=INK_2,
)
style_axes(ax1)
lost_series = [0, 0] + [s["lost"] for s in steps]
ax2.bar(x, [v / 1000 for v in lost_series], width=0.55, color=GREY, zorder=2)
for xi, v in zip(x, lost_series):
    if v:
        ax2.text(xi, v / 1000 + 0.05, f"{v / 1000:.1f}", ha="center", fontsize=8.5)
ax2.axhline(SEPARATION_MW / 1000, color=INK_2, lw=1, ls=(0, (4, 3)))
ax2.annotate(
    "~2.5 GW lost on the day before Iberia lost synchronism with Europe",
    (x[0], SEPARATION_MW / 1000),
    xytext=(2, 3),
    textcoords="offset points",
    fontsize=8.5,
    color=INK_2,
)
ax2.set_ylabel("Generation lost (GW)", color=INK_2)
ax2.set_ylim(0, 3.2)
ax2.set_xticks(x, labels_x, fontsize=8.5)
style_axes(ax2)
title(
    fig,
    "2 · Same event, two systems: fixed power factor vs voltage control",
    f"With renewables in Q(V) control, automatic reactors and full reactive "
    f"reference from Spanish units, the event peaks at {rec_ev_kv:.0f} kV and "
    "nothing trips",
)
footer(fig)
fig.savefig(OUT / "02_voltage_timeline.png", dpi=160)
plt.close(fig)

# Figure 3: island frequency.
tt = [0.0] + [p_[0] for p_ in trace]
ff = [50.0] + [p_[1] for p_ in trace]
fig, ax = plt.subplots(figsize=(12, 6))
fig.subplots_adjust(left=0.08, right=0.97, top=0.8, bottom=0.14)
ax.plot(tt, ff, color=CRITICAL, lw=2.2, zorder=3)
for th in stages:
    ax.axhline(th, color=GRID_C, lw=0.8, zorder=1)
ax.axhline(47.5, color=INK_2, lw=1, ls=(0, (4, 3)))
ax.annotate(
    "47.5 Hz: generators disconnect",
    (0, 47.5),
    xytext=(2, -12),
    textcoords="offset points",
    fontsize=8.5,
    color=INK_2,
)
for t_, f_, e in events:
    if e.startswith("UFLS"):
        ax.scatter(t_, f_, s=30, color=INK, zorder=4)
ax.annotate(
    "6 load-shedding stages,\n49.0-48.0 Hz",
    (events[1][0], events[1][1]),
    xytext=(40, 10),
    textcoords="offset points",
    fontsize=9,
    arrowprops={"arrowstyle": "-", "color": INK_2, "lw": 0.8},
)
ax.set_xlim(0, max(tt) * 1.15)
ax.set_ylim(47.2, 50.2)
ax.set_xlabel("Seconds after the AC ties to France open", color=INK_2)
ax.set_ylabel("Frequency (Hz)", color=INK_2)
style_axes(ax)
title(
    fig,
    "3 · Island frequency after separation",
    f"Deficit {deficit0:.0f} MW at separation against "
    f"{ek / 1000:.1f} GWs of rotating inertia · load shedding cannot catch it · "
    "single-mass model with the trip wave lumped at t = 0, so faster than the "
    "seconds it took on the day",
)
footer(fig)
fig.savefig(OUT / "03_island_frequency.png", dpi=160)
plt.close(fig)

# Figure 4: networkx - CGMES topology at separation, and the trip graph.
fig, (g1, g2) = plt.subplots(
    1, 2, figsize=(13, 6.8), gridspec_kw={"width_ratios": [1, 1.25]}
)
fig.subplots_adjust(left=0.01, right=0.99, top=0.8, bottom=0.08, wspace=0.05)
cpos = {}
for n, d in CG.nodes(data=True):
    nm = d.get("name", "")
    if nm in POS:
        cpos[n] = POS[nm]
    elif nm == "Granada 220":
        cpos[n] = (-3.2, 36.7)
vsc = {d["name"]: n for n, d in CG.nodes(data=True) if d.get("kind") == "VsConverter"}
cpos[vsc["INELFE converter Spain"]] = (3.0, 41.3)
cpos[vsc["INELFE converter France"]] = (3.6, 43.2)
for n in dc_nodes:
    end1 = n.endswith(("_1", "_1G"))
    ground = n.endswith("G")
    cpos[n] = (
        (4.5 if ground else 3.9),
        (41.2 if end1 else 43.3) if ground else (41.6 if end1 else 42.9),
    )
comp = {n: k for k, c in enumerate(nx.connected_components(H2)) for n in c}
fr_comp = comp[next(n for n in CG if name_of.get(n) == "France")]
for u, v, k, d in CG.edges(keys=True, data=True):
    xs, ys = zip(cpos[u], cpos[v])
    if (u, v, k) in ties or (v, u, k) in ties:
        g1.plot(xs, ys, color=CRITICAL, lw=1.5, ls=(0, (2, 2)), zorder=1)
        mx, my = (xs[0] + xs[1]) / 2, (ys[0] + ys[1]) / 2
        g1.scatter(
            mx, my, marker="X", s=90, color=CRITICAL, zorder=4, edgecolor=SURFACE
        )
    elif d["kind"] == "DCLineSegment":
        g1.plot(xs, ys, color=AQUA, lw=3, zorder=1)
    elif "side" in d:
        g1.plot(xs, ys, color=AQUA, lw=1.2, zorder=1)
    else:
        g1.plot(xs, ys, color=AXIS, lw=1.6, zorder=1)
for n, (x_, y_) in cpos.items():
    d = CG.nodes[n]
    if d.get("dc"):
        g1.scatter(x_, y_, marker="s", s=30, color=AQUA, zorder=3)
    elif d.get("kind") == "VsConverter":
        g1.scatter(
            x_, y_, marker="D", s=80, color=SURFACE, edgecolor=AQUA, lw=2, zorder=3
        )
    else:
        g1.scatter(x_, y_, s=40, color=INK if comp[n] == fr_comp else BLUE, zorder=3)
g1.annotate(
    "HVDC INELFE\n(DC side read\nfrom CGMES)",
    (3.9, 42.25),
    xytext=(10, 0),
    textcoords="offset points",
    ha="left",
    va="center",
    fontsize=8.5,
    color=INK_2,
)
for nm in ("France", "Catalonia", "Madrid", "Lisbon", "Seville"):
    n = next(k for k, d in CG.nodes(data=True) if d.get("name") == nm)
    g1.annotate(
        nm,
        cpos[n],
        xytext=(-6, 6),
        textcoords="offset points",
        fontsize=8.5,
        ha="right",
        color=INK,
    )
g1.set_aspect(1 / 0.76)
g1.set_xlim(-10, 6.2)
g1.set_ylim(35.5, 44)
g1.axis("off")
g1.set_title(
    "nx.read_cgmes of the exported model, AC ties open",
    loc="left",
    fontsize=10.5,
    color=INK_2,
)
g1.text(
    -9.8,
    35.7,
    f"AC ties open: {nx.number_connected_components(H)} component "
    f"(HVDC still joins) · HVDC open: {nx.number_connected_components(H2)}",
    fontsize=9,
    color=INK,
)

sub = T.subgraph({"Event"} | reach).copy()
lay = {"Event": (0, 0)}
for depth, layer in enumerate(nx.bfs_layers(sub, "Event")):
    for k, n in enumerate(sorted(layer, key=str)):
        lay[n] = (depth * 2.2, -k * 1.2)
for u, v in sub.edges():
    rad = 0.35 if lay[u][0] > lay[v][0] else 0.0
    g2.annotate(
        "",
        xy=lay[v],
        xytext=lay[u],
        arrowprops={
            "arrowstyle": "-|>,head_length=0.5,head_width=0.25",
            "color": GREY if rad else INK_2,
            "lw": 1.2,
            "connectionstyle": f"arc3,rad={rad}",
            "shrinkA": 30,
            "shrinkB": 30,
        },
    )
for n, (x_, y_) in lay.items():
    is_cut = n in cut
    txt = (
        "Renewable drop\n12:32:40"
        if n == "Event"
        else short[n]
        .replace(" and thermo-solar", "\nand thermo-solar")
        .replace(" 400/220 kV", "\n400/220 kV")
    )
    g2.text(
        x_,
        y_,
        txt,
        ha="center",
        va="center",
        fontsize=8.8,
        zorder=5,
        color=SURFACE if n == "Event" else INK,
        linespacing=1.15,
        bbox={
            "boxstyle": "round,pad=0.5",
            "fc": INK if n == "Event" else SURFACE,
            "ec": "#0aac23"
            if is_cut
            else (CRITICAL if short.get(n) in chokes else AXIS),
            "lw": 2.4 if is_cut or short.get(n) in chokes else 1,
        },
    )
g2.set_xlim(-1.4, 2.2 * (max(p_[0] for p_ in lay.values()) / 2.2) + 1.6)
g2.set_ylim(min(p_[1] for p_ in lay.values()) - 1.6, 1.6)
g2.axis("off")
g2.set_title(
    "Trip-propagation graph, analysed with the attack-path functions",
    loc="left",
    fontsize=10.5,
    color=INK_2,
)
g2.text(
    -1.3,
    min(p_[1] for p_ in lay.values()) - 1.4,
    f"choke_points: {', '.join(sorted(chokes))}\n"
    f"defense_cut(on='nodes'): {', '.join(short[c] for c in cut)}\n"
    f"pandapower check, that setting raised to 440 kV: {fix_outcome}, "
    f"{fix_lost:.0f} MW lost",
    fontsize=9,
    color=INK,
    va="bottom",
)
g2.legend(
    handles=[
        Line2D(
            [],
            [],
            marker="s",
            ls="",
            markerfacecolor=SURFACE,
            markeredgecolor=CRITICAL,
            markeredgewidth=2.4,
            markersize=10,
            label="Choke point",
        ),
        Line2D(
            [],
            [],
            marker="s",
            ls="",
            markerfacecolor=SURFACE,
            markeredgecolor="#0aac23",
            markeredgewidth=2.4,
            markersize=10,
            label="defense_cut: fix this setting",
        ),
    ],
    loc="upper right",
    frameon=False,
    fontsize=9,
    labelcolor=INK_2,
)
title(
    fig,
    "4 · The networkx side: HVDC topology and where to break the cascade",
    "Left: the AC ties open but the HVDC link still joins Spain and France, as on "
    "the day · right: which protection settings every cascade path depends on",
)
footer(fig)
fig.savefig(OUT / "04_networkx_analysis.png", dpi=160)
plt.close(fig)

# Console image.
log()
log(f"Saved 5 figures to {OUT.name}/")
wrapped = []
for line in LOG:
    while len(line) > 118:
        cutp = line.rfind(" ", 0, 118)
        wrapped.append(line[:cutp])
        line = "      " + line[cutp + 1 :]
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
