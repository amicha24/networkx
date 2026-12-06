# networkx against pandapower on the MV Oberrhein grid

This study compares the `distribution_grids` functions with pandapower on
pandapower's MV Oberrhein network (`pandapower.networks.mv_oberrhein`).
That network has two 110/20 kV substations and six normally-open tie
switches. `nx.from_pandapower` converts it: buses are nodes, lines and
transformers are edges, and a line is "open" when one of its switches is
open. The study keeps the MV buses and feeds them from the transformers'
low-voltage buses, as in the example in the `from_pandapower` docstring.

1. Topology: for every closed section, `section_contingencies` and
   `pandapower.topology.unsupplied_buses` are compared on which buses are
   interrupted and which ties restore them all. Both are timed.
2. Power flow: every restoration that topology allows is run as an AC load
   flow in pandapower, in the `"load"` (high load) and `"generation"`
   (high PV) scenarios of the network. Each result is checked against
   0.9-1.1 pu bus voltage and 100 % line and transformer loading.

## Results

From a run on 2026-12-06 with pandapower 3.5.6:

- Interrupted buses and restoring ties are identical in networkx and
  pandapower for all 175 sections. networkx answers in one call of 2.3 ms.
  The pandapower loops take 0.36 s for the interrupted buses and 3.6 s
  for the ties.
- Topology says 139 of the 175 sections can be restored, through 231
  section-tie pairs.
- At high load, 129 of those 231 restorations break a limit, and only 92
  sections keep a usable tie. At high PV, all of them pass.

## Run

```
pip install pandapower matplotlib numba
python pandapower_compare.py out/
```

numba is optional; it speeds up the load flows. Run the script from this
folder with this branch of networkx installed (`pip install -e .` at the
repository root). It writes `results.json` and five figures to `out/`,
the last one being the console output.

## Limits

- Lines only: bus-bus switches and the HV side are not in the graph.
- One tie per restoration, as in `section_contingencies`. Splitting the
  interrupted buses over several ties is not tried.
- Steady state only. Each restoration is a single load flow at the
  scenario's load and generation, with no switching transients and no
  protection settings.
