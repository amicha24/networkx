"""Fault-and-restoration simulation on a generated distribution grid.

Uses random_distribution_feeder_graph and the distribution_grids analysis
functions from this branch. Writes PNG figures to the output directory
given as the first argument (default out/).
"""

import statistics
import sys
from pathlib import Path

import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

import networkx as nx

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "out")
OUT.mkdir(parents=True, exist_ok=True)

# Reference palette (light mode): first three categorical slots, which
# validate all-pairs, plus chrome and the critical status color.
FEEDER_COLORS = ["#257de0", "#f47230", "#00b894"]
FEEDER_NAMES = ["Feeder A", "Feeder B", "Feeder C"]
INK, INK_2 = "#191919", "#666666"
GRID, AXIS = "#e7e7e7", "#c2c2c2"
CRITICAL = "#dc3c3d"
SURFACE = "#ffffff"

# Inter if installed, else matplotlib's default font (avoids a warning per text).
FONT = (
    "Inter" if any(f.name == "Inter" for f in fm.fontManager.ttflist) else "DejaVu Sans"
)
plt.rcParams.update(
    {
        "font.family": FONT,
        "font.size": 10,
        "text.color": INK,
        "axes.labelcolor": INK_2,
        "xtick.color": INK_2,
        "ytick.color": INK_2,
        "figure.facecolor": SURFACE,
        "axes.facecolor": SURFACE,
        "savefig.facecolor": SURFACE,
    }
)

LOG = []


def log(line=""):
    print(line)
    LOG.append(line)


# --------------------------------------------------------------------------
# 1. Build a grid and pick an instructive fault
# --------------------------------------------------------------------------
N, FEEDERS, TIES = 48, 3, 3


def pick_scenario():
    """Choose a seed whose worst restorable mid-feeder fault is mid-sized."""
    for seed in range(200):
        G = nx.random_distribution_feeder_graph(
            N, FEEDERS, lateral_prob=0.35, n_ties=TIES, mean_length=0.4, seed=seed
        )
        res = nx.section_contingencies(G)
        candidates = [
            (len(r["interrupted"]), s)
            for s, r in res.items()
            if s[0] != 0 and r["restored_by"]
        ]
        exposed = [s for s, r in res.items() if not r["restored_by"]]
        if not candidates or len(exposed) < 3:
            continue
        size, section = max(candidates)
        if 9 <= size <= 14:
            return seed, G, res, section
    raise RuntimeError("no suitable scenario found")


seed, G, contingencies, fault = pick_scenario()
sub = G.graph["substation"]

log("$ python feeder_fault.py")
log(f"networkx {nx.__version__}")
log()
log(
    f"[1] Generated grid: seed={seed}, {G.number_of_nodes()} nodes, "
    f"{FEEDERS} feeders, {TIES} tie switches"
)
log(f"    is_radial          -> {nx.is_radial(G)}")
log(f"    unsupplied_nodes   -> {nx.unsupplied_nodes(G) or 'none'}")
lengths = [d for *_, d in G.edges(data="length")]
log(
    f"    section length     -> mean {statistics.mean(lengths):.2f} km, "
    f"total {sum(lengths):.1f} km"
)
heads = nx.trace_feeders(G)
for f in range(FEEDERS):
    buses = [v for v in heads if G.nodes[v]["feeder"] == f]
    log(f"    {FEEDER_NAMES[f]:<9}          -> {len(buses)} buses")

# --------------------------------------------------------------------------
# 2. Layout: tidy tree, substation on the left, one band per feeder
# --------------------------------------------------------------------------
T = nx.bfs_tree(nx.operating_graph(G), sub)
pos_y, depth = {}, nx.shortest_path_length(T, sub)
counter = [0.0]


def place(v):
    children = sorted(T.successors(v), key=lambda c: G.nodes[c].get("feeder", 0))
    if not children:
        pos_y[v] = counter[0]
        counter[0] += 1
        return
    for i, c in enumerate(children):
        if v == sub and i:
            counter[0] += 1.2  # gap between feeder bands
        place(c)
    pos_y[v] = statistics.mean(pos_y[c] for c in children)


place(sub)
top = max(pos_y.values())
pos = {v: (depth[v], top - pos_y[v]) for v in G}
pos[sub] = (-0.8, pos[sub][1])  # longer first sections leave room for labels


TIES_ALL = [(u, v) for u, v, st in G.edges(data="status") if st == "open"]
TIE_RAD = {}


def _bezier(p0, p2, rad, n=24):
    (x1, y1), (x2, y2) = p0, p2
    cx = (x1 + x2) / 2 + rad * (y2 - y1)
    cy = (y1 + y2) / 2 - rad * (x2 - x1)
    pts = []
    for i in range(2, n - 1):
        t = i / n
        pts.append(
            (
                (1 - t) ** 2 * x1 + 2 * (1 - t) * t * cx + t**2 * x2,
                (1 - t) ** 2 * y1 + 2 * (1 - t) * t * cy + t**2 * y2,
            )
        )
    return pts


def route_ties(ax):
    """Pick an arc bend per tie that keeps it clear of other buses."""
    disp = {v: ax.transData.transform(pos[v]) for v in G}
    for u, v in TIES_ALL:
        others = [p for w, p in disp.items() if w not in (u, v)]
        best = None
        for rad in (-0.2, 0.2, -0.35, 0.35, -0.5, 0.5):
            pts = _bezier(disp[u], disp[v], rad)
            clearance = min(
                ((px - ox) ** 2 + (py - oy) ** 2) ** 0.5
                for px, py in pts
                for ox, oy in others
            )
            if best is None or clearance > best[0] + 4:
                best = (clearance, rad)
        TIE_RAD[frozenset((u, v))] = best[1]


def feeder_color(H, v):
    """Color of the feeder supplying v in H, or None if unsupplied."""
    if v == sub:
        return INK
    try:
        head = nx.supply_path(H, v)[1]
    except nx.NetworkXNoPath:
        return None
    return FEEDER_COLORS[G.nodes[head]["feeder"]]


def draw_tie(ax, u, v, color, solid):
    rad = TIE_RAD[frozenset((u, v))]
    ax.annotate(
        "",
        xy=pos[v],
        xytext=pos[u],
        arrowprops={
            "arrowstyle": "-",
            "color": color,
            "lw": 2 if solid else 1.4,
            "linestyle": "-" if solid else (0, (3, 3)),
            "connectionstyle": f"arc3,rad={rad}",
            "shrinkA": 5,
            "shrinkB": 5,
        },
        zorder=1,
    )


def draw_grid(H, ax, *, fault_section=None, highlight=()):
    ax.set_xlim(-2.6, max(depth.values()) + 0.8)
    ax.set_ylim(-1.5, top + 1.8)
    if not TIE_RAD:
        route_ties(ax)
    ties = {frozenset(t) for t in TIES_ALL}
    closed = [(u, v) for u, v, s in H.edges(data="status") if s != "open"]
    opened = [(u, v) for u, v, s in H.edges(data="status") if s == "open"]

    for u, v in closed:
        if frozenset((u, v)) in ties:
            draw_tie(ax, u, v, feeder_color(H, u) or AXIS, solid=True)
            continue
        cu = feeder_color(H, v) if v != sub else feeder_color(H, u)
        color = cu if cu and cu != INK else AXIS
        ax.plot(
            *zip(pos[u], pos[v]), color=color, lw=2, zorder=1, solid_capstyle="round"
        )

    for u, v in opened:
        if frozenset((u, v)) in ties:
            draw_tie(ax, u, v, INK_2, solid=False)
        else:  # an opened line section (the isolated fault)
            ax.plot(
                *zip(pos[u], pos[v]), color=CRITICAL, lw=1.4, ls=(0, (3, 3)), zorder=1
            )

    for v in H:
        x, y = pos[v]
        if v == sub:
            ax.scatter(
                x,
                y,
                s=260,
                marker="s",
                color=INK,
                zorder=3,
                edgecolor=SURFACE,
                linewidth=2,
            )
            continue
        c = feeder_color(H, v)
        if c is None:
            ax.scatter(
                x,
                y,
                s=70,
                facecolor=SURFACE,
                edgecolor="#9c9c9c",
                linewidth=1.5,
                zorder=3,
            )
        else:
            ring = INK if v in highlight else SURFACE
            ax.scatter(
                x,
                y,
                s=70,
                color=c,
                edgecolor=ring,
                linewidth=1.6 if v in highlight else 2,
                zorder=3,
            )

    # Direct feeder labels next to each feeder head.
    sx, sy = pos[sub]
    for v in G[sub]:
        f = G.nodes[v]["feeder"]
        x, y = pos[v]
        above = y >= sy - 0.5
        ax.text(
            x - 0.12,
            y + (0.45 if above else -0.45),
            FEEDER_NAMES[f],
            color=INK,
            fontsize=10,
            fontweight="semibold",
            ha="right",
            va="bottom" if above else "top",
        )
    ax.text(
        sx - 0.3, sy, "Substation", ha="right", va="center", color=INK_2, fontsize=9
    )

    if fault_section:
        (x1, y1), (x2, y2) = pos[fault_section[0]], pos[fault_section[1]]
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        ax.scatter(
            mx,
            my,
            marker="X",
            s=190,
            color=CRITICAL,
            zorder=4,
            edgecolor=SURFACE,
            linewidth=1.5,
        )
        ax.text(
            mx,
            my + 1.0,
            f"Fault {fault_section[0]}–{fault_section[1]}",
            ha="center",
            va="bottom",
            color=INK,
            fontsize=9,
            fontweight="semibold",
            zorder=5,
            bbox={"boxstyle": "round,pad=0.25", "fc": SURFACE, "ec": CRITICAL, "lw": 1},
        )

    ax.axis("off")


def legend(ax, extra=()):
    handles = [
        Line2D([], [], marker="o", ls="", color=c, markersize=8, label=n)
        for c, n in zip(FEEDER_COLORS, FEEDER_NAMES)
    ]
    handles += [
        Line2D([], [], marker="s", ls="", color=INK, markersize=9, label="Substation"),
        Line2D([], [], color=INK_2, lw=1.4, ls=(0, (3, 3)), label="Open switch"),
        *extra,
    ]
    ax.legend(
        handles=handles,
        loc="upper left",
        bbox_to_anchor=(0, -0.01),
        ncol=len(handles),
        frameon=False,
        fontsize=9,
        labelcolor=INK_2,
        handletextpad=0.4,
        columnspacing=1.4,
    )


def save(fig, name, title, subtitle):
    fig.text(0.04, 0.955, title, fontsize=15, fontweight="semibold", color=INK)
    fig.text(0.04, 0.915, subtitle, fontsize=10.5, color=INK_2)
    fig.savefig(OUT / name, dpi=160)
    plt.close(fig)


def new_fig():
    fig, ax = plt.subplots(figsize=(12, 7.2))
    fig.subplots_adjust(left=0.03, right=0.98, top=0.88, bottom=0.08)
    return fig, ax


# --------------------------------------------------------------------------
# 3. Stage 1: normal operation
# --------------------------------------------------------------------------
fig, ax = new_fig()
draw_grid(G, ax)
legend(ax)
save(
    fig,
    "01_normal_operation.png",
    "1 · Normal operation",
    f"{N - 1} buses on {FEEDERS} radial feeders · {TIES} normally-open tie "
    "switches between feeder ends",
)

# --------------------------------------------------------------------------
# 4. Stage 2: fault on a section
# --------------------------------------------------------------------------
u, v = fault
interrupted = contingencies[fault]["interrupted"]
H_fault = nx.apply_switching(G, to_open=[fault])
lost = nx.unsupplied_nodes(H_fault)
assert lost == interrupted

log()
log(
    f"[2] Fault on section {u}-{v} ({FEEDER_NAMES[G.nodes[v]['feeder']]}), "
    "breaker opens"
)
log(f"    unsupplied_nodes   -> {len(lost)} buses: {sorted(lost)}")
log(f"    is_radial          -> {nx.is_radial(H_fault)}")

fig, ax = new_fig()
draw_grid(H_fault, ax, fault_section=fault)
legend(
    ax,
    [
        Line2D(
            [],
            [],
            marker="o",
            ls="",
            markerfacecolor=SURFACE,
            markeredgecolor="#9c9c9c",
            markersize=8,
            label="Unsupplied bus",
        )
    ],
)
save(
    fig,
    "02_fault.png",
    f"2 · Fault on section {u}–{v}",
    f"The section is isolated and {len(lost)} buses downstream lose supply",
)

# --------------------------------------------------------------------------
# 5. Stage 3: restoration through a tie switch
# --------------------------------------------------------------------------
ties = contingencies[fault]["restored_by"]
tie = ties[0]
H_restored = nx.apply_switching(H_fault, to_close=[tie])
new_heads = nx.trace_feeders(H_restored)
backup = FEEDER_NAMES[G.nodes[new_heads[v]]["feeder"]]

log()
log(f"[3] section_contingencies[{fault}]['restored_by'] -> {ties}")
log(f"    close tie {tie[0]}-{tie[1]}")
log(f"    unsupplied_nodes   -> {nx.unsupplied_nodes(H_restored) or 'none'}")
log(f"    is_radial          -> {nx.is_radial(H_restored)}")
log(f"    trace_feeders      -> {len(lost)} buses now on {backup}")
path = nx.supply_path(H_restored, v)
label = f"supply_path({v})"
log(f"    {label:<19}-> {' -> '.join(map(str, path))}")

fig, ax = new_fig()
draw_grid(H_restored, ax, fault_section=fault, highlight=lost)
legend(
    ax,
    [
        Line2D(
            [],
            [],
            marker="o",
            ls="",
            markerfacecolor=FEEDER_COLORS[G.nodes[new_heads[v]]["feeder"]],
            markeredgecolor=INK,
            markeredgewidth=1.6,
            markersize=8,
            label=f"Restored via tie {tie[0]}–{tie[1]}",
        )
    ],
)
save(
    fig,
    "03_restored.png",
    f"3 · Restored by closing tie {tie[0]}–{tie[1]}",
    f"All {len(lost)} buses are back on supply, now fed from {backup}; "
    "the grid stays radial",
)

# --------------------------------------------------------------------------
# 6. N-1 overview of every section
# --------------------------------------------------------------------------
rows = sorted(
    contingencies.items(),
    key=lambda kv: (-len(kv[1]["interrupted"]), str(kv[0])),
)[:16][::-1]
restorable_total = sum(1 for r in contingencies.values() if r["restored_by"])
exposed = [s for s, r in contingencies.items() if not r["restored_by"]]
worst_exposed = max(exposed, key=lambda s: len(contingencies[s]["interrupted"]))

log()
log(f"[4] N-1 over all {len(contingencies)} closed sections")
log(f"    restorable by a tie  -> {restorable_total}")
log(f"    no backup            -> {len(exposed)}")
log(
    f"    worst without backup -> section {worst_exposed[0]}-{worst_exposed[1]}, "
    f"{len(contingencies[worst_exposed]['interrupted'])} buses"
)

# Restorable sections recede; sections without backup carry the critical
# status color, always named in the legend.
RESTORABLE, EXPOSED = "#b0b0b0", CRITICAL
fig, ax = plt.subplots(figsize=(12, 7.2))
fig.subplots_adjust(left=0.2, right=0.95, top=0.82, bottom=0.08)
labels, values, colors = [], [], []
for (a, b), r in rows:
    feeder = FEEDER_NAMES[G.nodes[b]["feeder"]]
    labels.append(f"{feeder} · {a}–{b}")
    values.append(len(r["interrupted"]))
    colors.append(RESTORABLE if r["restored_by"] else EXPOSED)
y = range(len(rows))
ax.barh(y, values, height=0.62, color=colors, edgecolor=SURFACE, linewidth=2, zorder=2)
for yi, val in zip(y, values):
    ax.text(val + 0.25, yi, str(val), va="center", fontsize=9, color=INK)
ax.set_yticks(list(y), labels, fontsize=9.5)
ax.tick_params(axis="y", length=0, colors=INK)
ax.tick_params(axis="x", length=0)
ax.xaxis.grid(True, color=GRID, lw=0.8, zorder=0)
for side in ("top", "right", "left"):
    ax.spines[side].set_visible(False)
ax.spines["bottom"].set_color(AXIS)
ax.set_xlabel("Buses interrupted if the section fails")
ax.xaxis.set_major_locator(plt.MaxNLocator(integer=True))
ax.legend(
    handles=[
        Line2D(
            [],
            [],
            marker="s",
            ls="",
            color=RESTORABLE,
            markersize=9,
            label="Restorable by closing a tie",
        ),
        Line2D(
            [], [], marker="s", ls="", color=EXPOSED, markersize=9, label="No backup"
        ),
    ],
    loc="lower left",
    bbox_to_anchor=(-0.2, 1.0),
    ncol=2,
    frameon=False,
    labelcolor=INK_2,
)
fig.text(
    0.04,
    0.955,
    "4 · N-1 check: the 16 sections with the largest impact",
    fontsize=15,
    fontweight="semibold",
)
fig.text(
    0.04,
    0.915,
    f"{restorable_total} of {len(contingencies)} sections can be restored "
    f"through a tie switch; {len(exposed)} have no backup",
    fontsize=10.5,
    color=INK_2,
)
fig.savefig(OUT / "04_n1_overview.png", dpi=160)
plt.close(fig)

# --------------------------------------------------------------------------
# 7. Console output as an image
# --------------------------------------------------------------------------
log()
log(f"Saved 5 figures to {OUT}/")

fig = plt.figure(figsize=(12, 0.24 * len(LOG) + 0.6))
fig.patch.set_facecolor("#191919")
for i, line in enumerate(LOG):
    color = "#53c556" if line.startswith("$") else "#efefef"
    if line.startswith("["):
        color = "#84b9f3"
    fig.text(
        0.02,
        1 - (i + 1.2) / (len(LOG) + 2.2),
        line,
        family="DejaVu Sans Mono",
        fontsize=10,
        color=color,
        va="center",
    )
fig.savefig(OUT / "05_console_output.png", dpi=160, facecolor="#191919")
plt.close(fig)
