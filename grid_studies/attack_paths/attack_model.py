"""Illustrative attack graph of a DSO control system with DER and EV charging.

Efforts (attacker) and hardening costs (defender) are relative units on a
1-10 scale chosen for illustration, not measured values.
"""

import networkx as nx

# node: (label, zone)
NODES = {
    "internet": ("Internet", "Outside"),
    "contractor": ("Contractor laptop", "Outside"),
    "workstation": ("Office PC", "Enterprise IT"),
    "ad": ("Active Directory", "Enterprise IT"),
    "vpn": ("VPN gateway", "Enterprise IT"),
    "historian": ("Historian (DMZ)", "DMZ"),
    "jump": ("Jump host", "DMZ"),
    "scada": ("SCADA server", "Control centre"),
    "hmi": ("Operator HMI", "Control centre"),
    "eng": ("Engineering PC", "Control centre"),
    "gateway": ("Substation gateway", "Substation"),
    "station_hmi": ("Station HMI", "Substation"),
    "relay": ("Protection relay", "Substation"),
    "bay": ("Bay controller\n(breaker)", "Substation"),
    "der_cloud": ("DER aggregator\ncloud", "DER & EV"),
    "pv": ("PV inverters", "DER & EV"),
    "bess": ("Battery\ncontroller", "DER & EV"),
    "csms": ("OCPP back end\n(CSMS)", "DER & EV"),
    "chargers": ("EV charger\nfleet", "DER & EV"),
}

# (u, v, attacker move, effort, success probability, defence, defence cost)
EDGES = [
    (
        "internet",
        "workstation",
        "Phishing e-mail",
        2,
        0.4,
        "Mail filtering + awareness",
        5,
    ),
    ("internet", "vpn", "Exploit unpatched VPN", 4, 0.3, "Patch VPN + MFA", 2),
    (
        "workstation",
        "ad",
        "Credential theft, privilege escalation",
        4,
        0.35,
        "Tiered admin model",
        6,
    ),
    (
        "workstation",
        "historian",
        "Allowed SQL port to DMZ",
        3,
        0.3,
        "Close SQL port in firewall",
        1,
    ),
    ("ad", "jump", "Domain admin log-on", 2, 0.7, "Separate OT domain", 7),
    ("vpn", "jump", "Reused VPN credentials", 3, 0.4, "PAM + MFA on jump host", 2),
    (
        "historian",
        "scada",
        "Pivot over replication link",
        5,
        0.2,
        "Data diode for historian",
        3,
    ),
    ("jump", "eng", "RDP to engineering PC", 2, 0.6, "Session recording + MFA", 3),
    ("jump", "hmi", "RDP to operator HMI", 2, 0.6, "Restrict RDP to HMI", 2),
    ("hmi", "scada", "Operator session", 2, 0.6, "Least-privilege roles", 4),
    (
        "scada",
        "gateway",
        "IEC 60870-5-104 control, no auth",
        1,
        0.9,
        "IEC 62351 auth on 104 link",
        4,
    ),
    (
        "eng",
        "gateway",
        "Engineering access to gateway",
        3,
        0.5,
        "Signed configs + allow-list",
        3,
    ),
    (
        "eng",
        "relay",
        "Relay setting tool (IEC 61850 MMS)",
        3,
        0.5,
        "Settings change approval",
        4,
    ),
    ("gateway", "bay", "IEC 61850 MMS operate", 2, 0.7, "IEC 62351 RBAC on MMS", 5),
    ("gateway", "relay", "MMS setting change", 3, 0.5, "Relay password + logging", 4),
    (
        "gateway",
        "station_hmi",
        "Station LAN access",
        2,
        0.6,
        "Station LAN segmentation",
        3,
    ),
    (
        "contractor",
        "station_hmi",
        "Maintenance laptop on station LAN",
        2,
        0.5,
        "Supervised vendor access",
        2,
    ),
    ("station_hmi", "bay", "Local breaker control", 1, 0.8, "Two-person rule", 5),
    (
        "station_hmi",
        "relay",
        "Local relay access",
        3,
        0.5,
        "Relay password + logging",
        4,
    ),
    (
        "scada",
        "der_cloud",
        "Trusted DSO flexibility API",
        3,
        0.4,
        "Mutual TLS + scoped API",
        2,
    ),
    (
        "internet",
        "der_cloud",
        "Exposed API, weak auth",
        5,
        0.2,
        "Vendor API hardening",
        4,
    ),
    (
        "der_cloud",
        "pv",
        "Set-points via Modbus gateway",
        1,
        0.9,
        "Set-point limits in gateway",
        3,
    ),
    (
        "der_cloud",
        "bess",
        "Charge/discharge commands",
        2,
        0.8,
        "Command rate limits",
        3,
    ),
    ("internet", "csms", "Stolen operator credentials", 4, 0.25, "MFA on CSMS", 2),
    (
        "csms",
        "chargers",
        "OCPP 1.6 remote start/stop",
        1,
        0.95,
        "OCPP 2.0.1 security profile 3",
        6,
    ),
    (
        "internet",
        "chargers",
        "Rogue CSMS (OCPP without TLS)",
        6,
        0.1,
        "TLS with certificate pinning",
        4,
    ),
]

ENTRIES = ["internet", "contractor"]
GRID_TARGETS = ["relay", "bay"]
ALL_TARGETS = ["relay", "bay", "bess", "pv", "chargers"]


def build():
    G = nx.DiGraph()
    for n, (label, zone) in NODES.items():
        G.add_node(n, label=label, zone=zone)
    for u, v, move, effort, p, defence, cost in EDGES:
        G.add_edge(
            u,
            v,
            move=move,
            cost=effort,
            probability=p,
            defence=defence,
            hardening_cost=cost,
        )
    return G
