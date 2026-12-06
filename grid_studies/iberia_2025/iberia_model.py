"""Stylised 400 kV model of the Iberian system at noon on 28 April 2025.

This is NOT the real Iberian grid. Node locations follow real regions, but
line lengths, demand, generation and reactive capabilities are round
illustrative values chosen to reproduce the mechanism described by the
ENTSO-E Expert Panel: high export, few synchronous units in voltage
control, renewables in fixed power factor, manually switched shunt
reactors and overvoltage protection close to the operating voltage.
"""

import pandapower as pp

# name: (lon, lat)
NODES = {
    "France": (2.9, 42.9),
    "Catalonia": (2.0, 41.5),
    "Aragon": (-0.9, 41.65),
    "Basque": (-2.9, 43.2),
    "Castilla": (-4.7, 41.6),
    "Galicia": (-8.3, 42.8),
    "Madrid": (-3.7, 40.4),
    "Extremadura": (-6.6, 39.0),
    "Seville": (-5.9, 37.4),
    "Granada": (-3.6, 37.2),
    "Murcia": (-1.1, 38.0),
    "Valencia": (-0.4, 39.5),
    "Porto": (-8.6, 41.2),
    "Lisbon": (-9.1, 38.7),
    "Morocco link": (-5.6, 36.0),
}

# (from, to, km, circuits)
LINES = [
    ("France", "Catalonia", 160, 2),
    ("France", "Basque", 180, 2),
    ("Catalonia", "Aragon", 260, 2),
    ("Catalonia", "Valencia", 330, 2),
    ("Aragon", "Basque", 260, 1),
    ("Aragon", "Madrid", 300, 2),
    ("Basque", "Castilla", 240, 2),
    ("Castilla", "Madrid", 190, 2),
    ("Castilla", "Galicia", 340, 1),
    ("Galicia", "Porto", 150, 2),
    ("Porto", "Castilla", 330, 1),
    ("Porto", "Lisbon", 300, 2),
    ("Lisbon", "Extremadura", 260, 2),
    ("Extremadura", "Madrid", 260, 2),
    ("Extremadura", "Seville", 230, 2),
    ("Seville", "Granada", 250, 2),
    ("Granada", "Murcia", 260, 1),
    ("Murcia", "Valencia", 200, 2),
    ("Valencia", "Madrid", 350, 1),
    ("Seville", "Morocco link", 200, 1),
]
AC_TIES = {("France", "Catalonia"), ("France", "Basque")}

# Demand (MW) per node; Morocco is an export modelled as a load.
LOADS = {
    "Catalonia": 4000,
    "Aragon": 800,
    "Basque": 1500,
    "Castilla": 900,
    "Galicia": 900,
    "Madrid": 4800,
    "Extremadura": 400,
    "Seville": 1800,
    "Granada": 500,
    "Murcia": 900,
    "Valencia": 2600,
    "Porto": 1500,
    "Lisbon": 2800,
    "Morocco link": 800,
}

# Synchronous units in voltage control: (node, MW, q_min Mvar, q_max, region)
# Spanish units absorb far less than their capability (the panel found
# reactive output met the reference less than 75 % of the time); the
# Portuguese units behave as expected.
SYNC = [
    ("Extremadura", 2000, -330, 600, "ES", "Almaraz nuclear"),
    ("Valencia", 600, -150, 600, "ES", "Valencia CCGT"),
    ("Seville", 400, -290, 300, "ES", "Seville CCGT"),
    ("Lisbon", 700, -1200, 400, "PT", "Lisbon CCGT"),
    ("Porto", 800, -1500, 500, "PT", "Douro hydro"),
]
# What the Spanish units could absorb if they met their reference
# (used in the "recommendations" case).
SYNC_FULL_Q_LO = {"Almaraz nuclear": -900, "Valencia CCGT": -350, "Seville CCGT": -300}

# Renewables in fixed power factor: (node, MW, kind, trip voltage pu, name)
# They absorb reactive power in proportion to their output (tan phi 0.2).
# Overvoltage trip settings: the panel found some below required limits.
RES = [
    ("Granada", 284, "PV", 1.075, "Granada 400/220 kV transformer (PV behind it)"),
    ("Extremadura", 582, "PV", 1.065, "Badajoz PV and thermo-solar"),
    ("Extremadura", 1900, "PV", 1.10, "Extremadura PV"),
    ("Seville", 2400, "PV", 1.095, "Seville PV"),
    ("Granada", 900, "PV", 1.105, "Granada PV 400 kV"),
    ("Murcia", 1800, "PV", 1.09, "Murcia PV"),
    ("Castilla", 1500, "PV", 1.09, "Castilla PV"),
    ("Castilla", 1600, "Wind", 1.10, "Castilla wind"),
    ("Aragon", 1900, "Wind", 1.09, "Aragon wind"),
    ("Galicia", 1200, "Wind", 1.10, "Galicia wind"),
    ("Basque", 500, "Wind", 1.10, "Basque wind"),
    ("Catalonia", 700, "PV", 1.10, "Catalonia PV"),
    ("Valencia", 900, "PV", 1.10, "Valencia PV"),
    ("Madrid", 600, "PV", 1.10, "Madrid rooftop PV"),
    ("Porto", 800, "Wind", 1.10, "Portugal wind"),
    ("Lisbon", 600, "PV", 1.10, "Portugal PV"),
]
TAN_PHI = 0.2
LOAD_TAN = 0.2
RES_SCALE = 1.25  # scales the renewable list to an export of about 3.5 GW

# Shunt reactors (Mvar) and whether they are connected at 12:32. Several
# were switched out during the earlier low-voltage phase and needed manual
# reconnection.
REACTORS = [
    ("Madrid", 400, True),
    ("Aragon", 300, True),
    ("Castilla", 300, True),
    ("Catalonia", 300, True),
    ("Valencia", 300, True),
    ("Galicia", 200, True),
    ("Seville", 300, True),
    ("Basque", 200, True),
    # switched out during the low-voltage phase, manual reconnection pending
    ("Extremadura", 300, False),
    ("Granada", 200, False),
    ("Murcia", 200, False),
]

HVDC_EXPORT_MW = 1000
VSET = 1.04  # synchronous unit voltage set-point (416 kV)
AVR_GAIN = 40.0  # Mvar per MW of rating per pu voltage deviation  # constant-power HVDC Catalonia -> France


def build():
    net = pp.create_empty_network(f_hz=50.0, sn_mva=100.0)
    b = {}
    for name, (lon, lat) in NODES.items():
        b[name] = pp.create_bus(net, vn_kv=400, name=name, geodata=(lon, lat))
    # 220 kV bus behind the Granada 400/220 kV transformer
    b["Granada 220"] = pp.create_bus(
        net, vn_kv=220, name="Granada 220", geodata=(-3.4, 37.0)
    )
    pp.create_transformer_from_parameters(
        net,
        b["Granada"],
        b["Granada 220"],
        sn_mva=600,
        vn_hv_kv=400,
        vn_lv_kv=220,
        vk_percent=12,
        vkr_percent=0.3,
        pfe_kw=0,
        i0_percent=0,
        name="Granada 400/220",
    )
    pp.create_ext_grid(net, b["France"], vm_pu=1.02, name="Continental Europe")
    for f, t, km, n in LINES:
        pp.create_line_from_parameters(
            net,
            b[f],
            b[t],
            length_km=km,
            r_ohm_per_km=0.03,
            x_ohm_per_km=0.31,
            c_nf_per_km=12.5,
            max_i_ka=2.0,
            parallel=3 * n,
            name=f"{f} - {t}",
        )
    for node, p in LOADS.items():
        pp.create_load(
            net,
            b[node],
            p_mw=p,
            q_mvar=LOAD_TAN * p if node != "Morocco link" else 0.0,
            name=f"{node} demand",
        )
    for node, p, qmin, qmax, region, name in SYNC:
        g = pp.create_gen(net, b[node], p_mw=p, vm_pu=VSET, name=name)
        net.gen.loc[g, ["q_lo", "q_hi"]] = [qmin, qmax]
        net.gen.loc[g, "region"] = region
    net.sgen["trip_pu"] = 9.9
    net.sgen["gen"] = -1
    for node, p, kind, trip, name in RES:
        bus = b["Granada 220"] if name.startswith("Granada 400/220") else b[node]
        p = p * RES_SCALE
        # Aggregates stand for many plants with spread protection settings:
        # split them into four units with settings 0.6 % apart. The two plants
        # named in the report stay single.
        single = name.startswith(("Granada 400/220", "Badajoz"))
        offsets = [0.0] if single else [-0.009, -0.003, 0.003, 0.009]
        for k, off in enumerate(offsets):
            unit = name if single else f"{name} {k + 1}"
            i = pp.create_sgen(
                net,
                bus,
                p_mw=p / len(offsets),
                q_mvar=-TAN_PHI * p / len(offsets),
                name=unit,
                type=kind,
            )
            net.sgen.loc[i, "trip_pu"] = trip + off
            net.sgen.loc[i, "group"] = name
            # The Granada transformer protection sees the 400 kV side.
            net.sgen.loc[i, "measure_bus"] = b[node]
    for node, q, on in REACTORS:
        pp.create_shunt(
            net, b[node], q_mvar=q, p_mw=0, in_service=on, name=f"{node} reactor"
        )
    # Constant-power HVDC with no reactive support: a 1 GW withdrawal in
    # Catalonia and an injection in France (1 % losses).
    pp.create_load(
        net,
        b["Catalonia"],
        p_mw=HVDC_EXPORT_MW,
        q_mvar=0,
        name="HVDC INELFE converter (Spain)",
    )
    pp.create_sgen(
        net,
        b["France"],
        p_mw=0.99 * HVDC_EXPORT_MW,
        q_mvar=0,
        name="HVDC INELFE converter (France)",
        type="hvdc",
    )
    net.sgen.loc[net.sgen.type == "hvdc", "trip_pu"] = 9.9
    return net, b


DEBUG = False


class VoltageRunaway(RuntimeError):
    """No operating point exists once a unit reaches its reactive limit."""


def solve(net, qv_droop=None, max_rounds=300):
    """AC load flow with reactive limits and optional renewable Q(V).

    Synchronous units regulate their voltage set-point until they reach a
    reactive limit; they are then switched, one at a time, to a fixed
    injection at that limit (a static generator tagged ``pinned``), and
    switched back if the voltage returns to the set-point. Renewables keep
    a fixed power factor, or with ``qv_droop`` (Mvar per MW per pu) follow a
    Q(V) characteristic around the system set-point, limited to tan phi 0.33.
    """
    import numpy as np

    res = ~net.sgen.type.isin(["pinned", "hvdc"]) & net.sgen.in_service
    init = "results" if net.res_bus.size and net.res_bus.vm_pu.notna().all() else "flat"
    for _ in range(max_rounds):
        pp.runpp(net, max_iteration=50, init=init, enforce_q_lims=False)
        init = "results"
        changed = False
        rm = res.reindex(net.sgen.index, fill_value=False).to_numpy()
        p = net.sgen.p_mw.to_numpy()
        old = net.sgen.q_mvar.to_numpy()
        if qv_droop is not None:
            v = net.res_bus.vm_pu.loc[net.sgen.bus].to_numpy()
            target = np.clip(
                -TAN_PHI * p - qv_droop * p * (v - VSET), -0.33 * p, 0.33 * p
            )
            new = np.where(rm, old + 0.5 * (target - old), old)
        else:
            new = np.where(rm, -TAN_PHI * p, old)
        if np.abs(new - old).max() > 2:
            changed = True
        net.sgen["q_mvar"] = new
        # Release a pinned unit whose voltage came back past its set-point.
        for i in net.sgen.index[(net.sgen.type == "pinned") & net.sgen.in_service]:
            g = int(net.sgen.at[i, "gen"])
            v = net.res_bus.vm_pu.at[net.sgen.at[i, "bus"]]
            at_lo = net.sgen.at[i, "q_mvar"] <= net.gen.at[g, "q_lo"]
            if (at_lo and v < VSET - 0.004) or (not at_lo and v > VSET + 0.004):
                if DEBUG:
                    print("release", net.gen.at[g, "name"], round(float(v), 4))
                net.sgen.at[i, "in_service"] = False
                net.gen.at[g, "in_service"] = True
                changed = True
                break
        else:
            worst, excess = None, 1.0
            for g in net.gen.index[net.gen.in_service]:
                q = net.res_gen.at[g, "q_mvar"]
                over = max(net.gen.at[g, "q_lo"] - q, q - net.gen.at[g, "q_hi"])
                if over > excess:
                    worst, excess = g, over
            if worst is not None:
                g = worst
                q = net.res_gen.at[g, "q_mvar"]
                lim = (
                    net.gen.at[g, "q_lo"]
                    if q < net.gen.at[g, "q_lo"]
                    else net.gen.at[g, "q_hi"]
                )
                net.gen.at[g, "in_service"] = False
                old = net.sgen.index[(net.sgen.type == "pinned") & (net.sgen.gen == g)]
                if len(old):
                    i = old[0]
                    net.sgen.loc[i, ["q_mvar", "in_service"]] = [q, True]
                else:
                    i = pp.create_sgen(
                        net,
                        net.gen.at[g, "bus"],
                        p_mw=net.gen.at[g, "p_mw"],
                        q_mvar=q,
                        type="pinned",
                        name=f"{net.gen.at[g, 'name']} (at Q limit)",
                    )
                    net.sgen.at[i, "gen"] = g
                if DEBUG:
                    print("pin", net.gen.at[g, "name"], round(float(q)), "->", lim)
                # Ramp to the limit so the solution stays on the stable branch;
                # if it cannot, the voltage has run away.
                for qq in np.linspace(q, lim, max(2, int(abs(lim - q) // 20) + 2))[1:]:
                    net.sgen.at[i, "q_mvar"] = qq
                    try:
                        pp.runpp(
                            net, max_iteration=50, init="results", enforce_q_lims=False
                        )
                    except pp.LoadflowNotConverged:
                        raise VoltageRunaway(net.gen.at[g, "name"]) from None
                changed = True
        if not changed:
            return net
    raise RuntimeError("reactive control loop did not settle")


def unit_q(net):
    """Reactive output of each synchronous unit, whether regulating or pinned."""
    out = {}
    for g in net.gen.index:
        name = net.gen.at[g, "name"]
        pin = net.sgen.index[
            (net.sgen.type == "pinned") & (net.sgen.gen == g) & net.sgen.in_service
        ]
        if len(pin):
            out[name] = (float(net.sgen.at[pin[0], "q_mvar"]), "limit")
        elif net.gen.at[g, "in_service"]:
            out[name] = (float(net.res_gen.at[g, "q_mvar"]), "regulating")
    return out
