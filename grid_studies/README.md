# Grid studies

Scripts that use the power-grid features on this branch:
`random_distribution_feeder_graph`, the `distribution_grids` functions,
`read_cgmes`, `from_pandapower`, and the `attack_paths` functions. Each
folder has a README that explains what the study does and what it leaves
out.

| Folder | What it shows | Extra packages |
|---|---|---|
| `feeder_fault/` | A fault on a generated feeder grid, restoration through a tie switch, and an N-1 overview | matplotlib |
| `cgmes/` | A PowSyBl node-breaker model read with `read_cgmes`: a busbar fault, bay transfer to the other busbar, and the HVDC links | pypowsybl, matplotlib |
| `attack_paths/` | Attack paths, choke points and the cheapest defence plan in an illustrative DSO / DER / EV-charging network | matplotlib |
| `pandapower_compare/` | MV Oberrhein read with `from_pandapower`: `section_contingencies` against `pandapower.topology`, and an AC load-flow check of each restoration | pandapower, matplotlib (numba optional) |
| `iberia_2025/` | A stylised replay of the 28 April 2025 Iberian blackout | pandapower, pypowsybl, matplotlib |

## Run

Install this branch of networkx (`pip install -e .` at the repository
root) and the extra packages, then run a study from its own folder, for
example:

```
cd feeder_fault
python feeder_fault.py out/
```

Each script writes its figures, the last one being the console output,
to the folder given as the first argument (default `out/`, which git
ignores).

The values in `attack_paths/` and `iberia_2025/` are illustrative. They
are not real grid or security data.
