"""Export the stylised Iberian model to CGMES with PowSyBl, adding the HVDC link."""

import copy
import warnings

warnings.filterwarnings("ignore")
import pypowsybl as pyp  # noqa: E402


def export_cgmes(net, path):
    n = copy.deepcopy(net)
    n.sgen = n.sgen[~n.sgen.type.isin(["pinned", "hvdc"])].copy()
    n.load = n.load[~n.load.name.str.startswith("HVDC")].copy()
    n.gen["in_service"] = True
    n.gen["min_q_mvar"], n.gen["max_q_mvar"] = n.gen.q_lo, n.gen.q_hi
    n.gen = n.gen.drop(columns=["q_lo", "q_hi", "region"])
    n.sgen["min_q_mvar"] = -0.33 * n.sgen.p_mw
    n.sgen["max_q_mvar"] = 0.33 * n.sgen.p_mw
    n.sgen = n.sgen.drop(columns=["trip_pu", "gen", "measure_bus", "group"])
    p = pyp.network.convert_from_pandapower(n)
    # Add the HVDC link (Catalonia - France) as a VSC link.
    buses = p.get_bus_breaker_view_buses()

    def vl_of(name):
        bus_id = buses.index[buses.name == name][0]
        return buses.at[bus_id, "voltage_level_id"], bus_id

    (vl_es, bus_es), (vl_fr, bus_fr) = vl_of("Catalonia"), vl_of("France")
    p.create_vsc_converter_stations(
        id=["VSC_ES", "VSC_FR"],
        name=["INELFE converter Spain", "INELFE converter France"],
        voltage_level_id=[vl_es, vl_fr],
        bus_id=[bus_es, bus_fr],
        loss_factor=[0.5, 0.5],
        voltage_regulator_on=[False, False],
        target_v=[400, 400],
        target_q=[0, 0],
    )
    p.create_hvdc_lines(
        id="HVDC_INELFE",
        name="HVDC INELFE",
        converter_station1_id="VSC_ES",
        converter_station2_id="VSC_FR",
        r=1.0,
        nominal_v=320,
        max_p=2000,
        target_p=1000,
        converters_mode="SIDE_1_RECTIFIER_SIDE_2_INVERTER",
    )
    p.save(str(path), format="CGMES")
    return p
