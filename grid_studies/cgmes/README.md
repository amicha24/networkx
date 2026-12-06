# CGMES node-breaker model: busbar fault and HVDC links

This study exports PowSyBl's four-substation node-breaker test network
(`create_four_substations_node_breaker_network`) to CGMES and reads it back
with `read_cgmes`.

1. Cross-check against PowSyBl: switch states, line and load counts, the
   DC side (DC nodes, converters, DC lines), AC islands with and without
   `include_dc`, and the bus-branch view from `collapse_switches=True`.
2. Busbar fault on busbar 1 of S1VL2. The protection zone is everything
   reachable from the busbar through closed equipment other than breakers,
   and the breakers around that zone trip.
3. Restoration: the tripped bays move to busbar 2. Their busbar-1
   disconnectors open, their busbar-2 disconnectors close, and the
   breakers close again.
4. DC side: the path from S1 to S2 across an HVDC link, and the islands
   left after losing one or both DC lines.

An island counts as supplied if it holds a synchronous machine and at
least one load.

## Run

```
pip install pypowsybl matplotlib
python cgmes_simulation.py out/
```

Run it from this folder with this branch of networkx installed
(`pip install -e .` at the repository root). It takes a few seconds and
writes six figures to `out/` (the last one is the console output), plus
the exported CGMES files in `out/model/`.

## Limits

- The supply rule is topological. There is no load flow and no generator
  capacity check.
- The fault and transfer steps use the bay and switch names of the
  PowSyBl test network, so they do not carry over to other models.
