"""Attack-path simulation on an illustrative DSO / DER / EV-charging network.

Uses the attack_paths functions from this branch and the attack graph in
attack_model.py. Writes PNG figures to the output directory given as the
first argument (default out/).
"""

import sys
from pathlib import Path

import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
from attack_model import ALL_TARGETS, ENTRIES, GRID_TARGETS, build
from matplotlib.lines import Line2D
from matplotlib.patches import FancyBboxPatch

import networkx as nx

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "out")
OUT.mkdir(parents=True, exist_ok=True)

INK, INK_2, GRID_C, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
CRITICAL, GOOD, GOOD_TEXT, SURFACE, PLANE = (
    "#dc3c3d",
    "#0aac23",
    "#006c10",
    "#ffffff",
    "#f4f4f4",
)
GREY_BAR, BLUE = "#b0b0b0", "#257de0"
# Inter if installed, else matplotlib's default font (avoids a warning per text).
FONT = (
    "Inter" if any(f.name == "Inter" for f in fm.fontManager.ttflist) else "DejaVu Sans"
)
plt.rcParams.update({"font.family": FONT, "font.size": 10, "text.color": INK})

LOG = []


def log(line=""):
    print(line)
    LOG.append(line)


G = build()
label = nx.get_node_attributes(G, "label")


def short(n):
    return label[n].replace("\n", " ")


# --------------------------------------------------------------------------
# Analysis
# --------------------------------------------------------------------------
log("$ python attack_simulation.py")
log(
    f"[1] Attack graph: {G.number_of_nodes()} assets, {G.number_of_edges()} "
    f"attacker moves; entries: {', '.join(map(short, ENTRIES))}"
)
log("    (efforts, probabilities and defence costs are illustrative 1-10 units)")

before = nx.cheapest_attack_paths(G, ENTRIES, ALL_TARGETS)
likely = nx.most_likely_attack_paths(G, ENTRIES, ALL_TARGETS)
log()
log("[2] cheapest_attack_paths / most_likely_attack_paths")
for t in ALL_TARGETS:
    r = before[t]
    log(
        f"    {short(t):<25} effort {r['cost']:>2}  p={likely[t]['probability']:.2f}  "
        + " -> ".join(map(short, r["path"]))
    )

internet_bay = nx.cheapest_attack_paths(G, "internet", "bay")["bay"]
log()
log("[3] From the Internet only:")
log(
    f"    cheapest path to {short('bay')}: effort {internet_bay['cost']}: "
    + " -> ".join(map(short, internet_bay["path"]))
)
chokes = nx.choke_points(G, "internet", "bay")
log(f"    choke_points(Internet, bay controller) -> {[short(c) for c in chokes]}")
log(
    f"    choke_points(both entries, bay controller) -> "
    f"{nx.choke_points(G, ENTRIES, 'bay') or 'none (on-site access bypasses it)'}"
)
radius = nx.blast_radius(G, "scada")
log(
    f"    blast_radius(SCADA server) -> {len(radius)} assets: "
    + ", ".join(
        f"{short(n)} ({c})" for n, c in sorted(radius.items(), key=lambda x: x[1])
    )
)

grid_cost, grid_cut = nx.defense_cut(G, ENTRIES, GRID_TARGETS)
all_cost, all_cut = nx.defense_cut(G, ENTRIES, ALL_TARGETS)
node_cost, node_cut = nx.defense_cut(G, ENTRIES, GRID_TARGETS, on="nodes")
log()
log(f"[4] defense_cut(entries, protection relay + bay controller) -> cost {grid_cost}:")
for u, v in sorted(grid_cut, key=lambda e: G.edges[e]["hardening_cost"]):
    d = G.edges[u, v]
    log(f"    block {short(u)} -> {short(v)}: {d['defence']} ({d['hardening_cost']})")
H = nx.restricted_view(G, [], grid_cut)
after = nx.cheapest_attack_paths(H, ENTRIES, ALL_TARGETS)
log(
    f"    after the plan: grid targets reachable -> "
    f"{[short(t) for t in GRID_TARGETS if t in after] or 'none'}"
)
log(
    f"    DER/EV targets still reachable -> "
    f"{[short(t) for t in ALL_TARGETS if t in after]}"
)
log(f"    defense_cut for all five targets -> cost {all_cost}, {len(all_cut)} defences")
log(
    f"    defense_cut(..., on='nodes'), 1 unit per asset -> harden "
    f"{[short(n) for n in sorted(node_cut)]}"
)

# --------------------------------------------------------------------------
# Drawing helpers
# --------------------------------------------------------------------------
POS = {
    "internet": (0.0, 1.6),
    "workstation": (1.8, 2.3),
    "ad": (1.8, 3.3),
    "vpn": (1.8, 1.1),
    "historian": (3.6, 2.6),
    "jump": (3.6, 1.3),
    "hmi": (5.4, 2.9),
    "scada": (5.4, 1.85),
    "eng": (5.4, 0.7),
    "gateway": (7.2, 1.85),
    "station_hmi": (7.2, 0.45),
    "relay": (9.0, 2.6),
    "bay": (9.0, 1.25),
    "contractor": (9.0, -0.15),
    "csms": (1.8, -1.15),
    "chargers": (3.6, -2.05),
    "der_cloud": (3.6, -0.75),
    "pv": (5.4, -0.55),
    "bess": (5.4, -1.75),
}
ZONES = [
    ("Enterprise IT", 1.05, 2.55, 0.5, 3.8),
    ("DMZ", 2.85, 4.35, 0.5, 3.8),
    ("Control centre", 4.65, 6.15, 0.05, 3.8),
    ("Substation", 6.4, 9.8, 0.05, 3.8),
    ("DER & EV charging (vendor clouds and field devices)", 1.05, 6.15, -2.6, -0.15),
]
TARGET_SET = set(GRID_TARGETS) | set(ALL_TARGETS)
# Label placement for blocked moves: (dx, dy) in points and alignment.
CUT_LABEL = {
    ("workstation", "historian"): (0, -16, "center"),
    ("jump", "hmi"): (-10, 4, "right"),
    ("jump", "eng"): (0, -18, "center"),
    ("contractor", "station_hmi"): (-12, -14, "right"),
}


def draw_graph(
    ax,
    *,
    path_edges=(),
    path_nodes=(),
    cut=(),
    cut_labels=False,
    reachable=None,
    choke=(),
):
    cut_numbers = {
        e: i + 1
        for i, e in enumerate(
            sorted(cut, key=lambda e: (G.edges[e]["hardening_cost"], e))
        )
    }
    for name, x0, x1, y0, y1 in ZONES:
        ax.add_patch(
            FancyBboxPatch(
                (x0, y0),
                x1 - x0,
                y1 - y0,
                boxstyle="round,pad=0,rounding_size=0.12",
                fc=PLANE,
                ec="none",
                zorder=0,
            )
        )
        bottom = y1 < 0
        ax.text(
            x0 + 0.1,
            y0 + 0.1 if bottom else y1 - 0.1,
            name,
            ha="left",
            va="bottom" if bottom else "top",
            fontsize=9,
            color=INK_2,
            zorder=1,
        )

    boxes = {}
    for n, (x, y) in POS.items():
        entry, target = n in ENTRIES, n in TARGET_SET
        fc, tc, ec, lw = SURFACE, INK, AXIS, 1
        if entry:
            fc, tc, ec = INK, SURFACE, INK
        if target:
            ec, lw = INK, 1.8
        if n in path_nodes and not entry:
            ec, lw = CRITICAL, 2
        if reachable is not None and n not in reachable and not entry:
            tc = INK_2
        if n in choke:
            ec, lw = "#f2a600", 2.6
        boxes[n] = ax.text(
            x,
            y,
            label[n],
            ha="center",
            va="center",
            fontsize=8.6,
            color=tc,
            zorder=5,
            linespacing=1.15,
            bbox={
                "boxstyle": "round,pad=0.45,rounding_size=0.3",
                "fc": fc,
                "ec": ec,
                "lw": lw,
            },
        )
    ax.set_xlim(-0.75, 9.95)
    ax.set_ylim(-2.75, 3.95)
    ax.figure.canvas.draw()  # creates the box patches that arrows clip to
    path_edges = {tuple(e) for e in path_edges}
    for u, v, d in G.edges(data=True):
        on_path = (u, v) in path_edges
        is_cut = (u, v) in cut
        color = CRITICAL if on_path else AXIS
        lw = 2.2 if on_path else 1.0
        ax.annotate(
            "",
            xy=POS[v],
            xytext=POS[u],
            zorder=3 if on_path else 2,
            arrowprops={
                "arrowstyle": "-|>,head_length=0.5,head_width=0.25",
                "color": color,
                "lw": lw,
                "linestyle": (0, (3, 2)) if is_cut else "-",
                "shrinkA": 2,
                "shrinkB": 3,
                "patchA": boxes[u].get_bbox_patch(),
                "patchB": boxes[v].get_bbox_patch(),
                "connectionstyle": "arc3,rad=0.08",
            },
        )
        mx, my = (POS[u][0] + POS[v][0]) / 2, (POS[u][1] + POS[v][1]) / 2
        if on_path:
            ax.text(
                mx,
                my,
                str(d["cost"]),
                fontsize=8.5,
                color=SURFACE,
                ha="center",
                va="center",
                zorder=6,
                fontweight="semibold",
                bbox={"boxstyle": "circle,pad=0.25", "fc": CRITICAL, "ec": "none"},
            )
        if is_cut:
            num = cut_numbers.get((u, v), "")
            t = 0.35 if (u, v) == ("jump", "hmi") else 0.5  # avoid a crossing
            bx_ = POS[u][0] + t * (POS[v][0] - POS[u][0])
            by_ = POS[u][1] + t * (POS[v][1] - POS[u][1])
            ax.text(
                bx_,
                by_,
                str(num),
                fontsize=8.5,
                color=SURFACE,
                ha="center",
                va="center",
                zorder=6,
                fontweight="semibold",
                bbox={"boxstyle": "circle,pad=0.3", "fc": GOOD, "ec": SURFACE, "lw": 1},
            )
    if cut_labels:
        lines = sorted(cut, key=lambda e: cut_numbers[e])
        x0, y0 = 6.45, -0.75
        ax.text(
            x0,
            y0,
            "Defences chosen by defense_cut",
            fontsize=9.5,
            fontweight="semibold",
            va="top",
        )
        for i, (u, v) in enumerate(lines):
            d = G.edges[u, v]
            y = y0 - 0.42 * (i + 1)
            ax.text(
                x0 + 0.08,
                y,
                str(cut_numbers[(u, v)]),
                fontsize=8.5,
                color=SURFACE,
                ha="center",
                va="center",
                fontweight="semibold",
                bbox={"boxstyle": "circle,pad=0.3", "fc": GOOD, "ec": "none"},
            )
            ax.text(
                x0 + 0.32,
                y,
                f"{d['defence']}  ·  cost {d['hardening_cost']}",
                fontsize=9,
                va="center",
            )
            ax.text(
                x0 + 0.32,
                y - 0.17,
                f"blocks {short(u)} → {short(v)}",
                fontsize=8,
                va="center",
                color=INK_2,
            )
        total = sum(G.edges[e]["hardening_cost"] for e in cut)
        ax.text(
            x0,
            y0 - 0.42 * (len(lines) + 1) - 0.05,
            f"Total cost {total}",
            fontsize=9.5,
            fontweight="semibold",
            va="top",
        )
    ax.axis("off")


def finish(fig, ax, name, title, subtitle, handles):
    ax.legend(
        handles=handles,
        loc="upper left",
        bbox_to_anchor=(0, 0.0),
        ncol=len(handles),
        frameon=False,
        fontsize=9,
        labelcolor=INK_2,
        columnspacing=1.3,
        handletextpad=0.5,
    )
    fig.text(0.02, 0.955, title, fontsize=15, fontweight="semibold")
    fig.text(0.02, 0.915, subtitle, fontsize=10.5, color=INK_2)
    fig.savefig(OUT / name, dpi=160)
    plt.close(fig)


def new_fig():
    fig, ax = plt.subplots(figsize=(13, 7.6), dpi=160)
    fig.subplots_adjust(left=0.01, right=0.99, top=0.88, bottom=0.07)
    return fig, ax


BASE_HANDLES = [
    Line2D(
        [],
        [],
        marker="s",
        ls="",
        markerfacecolor=INK,
        markeredgecolor=INK,
        markersize=10,
        label="Attacker entry",
    ),
    Line2D(
        [],
        [],
        marker="s",
        ls="",
        markerfacecolor=SURFACE,
        markeredgecolor=INK,
        markeredgewidth=1.8,
        markersize=10,
        label="Target",
    ),
    Line2D([], [], color=AXIS, lw=1, label="Possible attacker move"),
]

# Figure 1: cheapest paths to the bay controller from each entry.
contractor_bay = before["bay"]
paths = [internet_bay["path"], contractor_bay["path"]]
edges = [e for p in paths for e in nx.utils.pairwise(p)]
nodes = {n for p in paths for n in p}
fig, ax = new_fig()
draw_graph(ax, path_edges=edges, path_nodes=nodes, choke=chokes)
finish(
    fig,
    ax,
    "01_attack_paths.png",
    "1 · Cheapest ways to operate a breaker",
    f"From the Internet: effort {internet_bay['cost']} through the DMZ and "
    f"control centre · on site: effort {contractor_bay['cost']} from a contractor "
    "laptop · numbers are move efforts",
    BASE_HANDLES
    + [
        Line2D([], [], color=CRITICAL, lw=2.2, label="Cheapest path"),
        Line2D(
            [],
            [],
            marker="s",
            ls="",
            markerfacecolor=SURFACE,
            markeredgecolor="#f2a600",
            markeredgewidth=2.6,
            markersize=10,
            label="Choke point (from the Internet)",
        ),
    ],
)

# Figure 2: defence plan for the grid targets.
reach_after = set()
for e in ENTRIES:
    reach_after |= nx.descendants(H, e)
fig, ax = new_fig()
draw_graph(ax, cut=grid_cut, cut_labels=True, reachable=reach_after)
finish(
    fig,
    ax,
    "02_defence_plan.png",
    f"2 · Cheapest defence plan for the relay and breaker: cost {grid_cost}",
    f"defense_cut picks {len(grid_cut)} defences that block every path from both "
    "entries · grey labels: assets the attacker can no longer reach",
    BASE_HANDLES
    + [
        Line2D(
            [],
            [],
            color=AXIS,
            lw=1,
            ls=(0, (3, 2)),
            marker="o",
            markerfacecolor=GOOD,
            markeredgecolor=GOOD,
            markersize=8,
            label="Blocked move (numbered defence)",
        ),
    ],
)

# Figure 3: attacker effort per target before and after the plan.
fig, ax = plt.subplots(figsize=(12, 6.4))
fig.subplots_adjust(left=0.2, right=0.95, top=0.8, bottom=0.11)
order = ALL_TARGETS[::-1]
ys = range(len(order))
h = 0.34
for i, t in enumerate(order):
    b = before[t]["cost"]
    ax.barh(i + h / 2 + 0.02, b, height=h, color=GREY_BAR, zorder=2)
    ax.text(b + 0.12, i + h / 2 + 0.02, str(b), va="center", fontsize=9)
    if t in after:
        a = after[t]["cost"]
        ax.barh(i - h / 2 - 0.02, a, height=h, color=BLUE, zorder=2)
        ax.text(a + 0.12, i - h / 2 - 0.02, str(a), va="center", fontsize=9)
    else:
        ax.text(
            0.12,
            i - h / 2 - 0.02,
            "✓ blocked: no attack path",
            va="center",
            fontsize=9,
            color=GOOD_TEXT,
            fontweight="semibold",
        )
ax.set_yticks(list(ys), [short(t) for t in order], fontsize=10)
ax.tick_params(axis="y", length=0, colors=INK)
ax.tick_params(axis="x", length=0, colors=INK_2)
ax.xaxis.grid(True, color=GRID_C, lw=0.8, zorder=0)
ax.xaxis.set_major_locator(plt.MaxNLocator(integer=True))
for s in ("top", "right", "left"):
    ax.spines[s].set_visible(False)
ax.spines["bottom"].set_color(AXIS)
ax.set_xlabel("Lowest attacker effort to compromise (illustrative units)", color=INK_2)
ax.legend(
    handles=[
        Line2D([], [], marker="s", ls="", color=GREY_BAR, markersize=9, label="Before"),
        Line2D(
            [],
            [],
            marker="s",
            ls="",
            color=BLUE,
            markersize=9,
            label=f"After the grid plan (cost {grid_cost})",
        ),
    ],
    loc="lower left",
    bbox_to_anchor=(-0.2, 1.0),
    ncol=2,
    frameon=False,
    labelcolor=INK_2,
)
fig.text(0.02, 0.955, "3 · What the grid plan buys", fontsize=15, fontweight="semibold")
fig.text(
    0.02,
    0.915,
    "Relay and breaker are cut off; DER and EV charging stay exposed through "
    f"their vendor clouds · covering all five targets costs {all_cost}",
    fontsize=10.5,
    color=INK_2,
)
fig.savefig(OUT / "03_effort_before_after.png", dpi=160)
plt.close(fig)

# Console output image.
log()
log(f"Saved 4 figures to {OUT.name}/")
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
fig.savefig(OUT / "04_console_output.png", dpi=160, facecolor="#191919")
plt.close(fig)
