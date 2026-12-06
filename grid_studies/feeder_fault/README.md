# Fault and restoration on a generated feeder grid

This study builds a 48-node MV grid with `random_distribution_feeder_graph`:
three radial feeders and three normally-open tie switches. It then follows
one fault with the `distribution_grids` functions.

1. Normal operation: `is_radial`, `unsupplied_nodes`, `trace_feeders`.
2. Fault: `apply_switching` opens the faulted section and
   `unsupplied_nodes` gives the buses that lose supply.
3. Restoration: `section_contingencies` lists the ties that restore those
   buses. Closing the first one with `apply_switching` brings them back, the
   grid stays radial, and `supply_path` shows the new route.
4. N-1 overview: for every closed section, the number of buses it
   interrupts and whether a tie can restore them.

The script takes the first seed, counting from 0, whose largest restorable
fault away from the substation interrupts 9 to 14 buses. That gives a
mid-sized case to look at.

## Run

```
pip install matplotlib
python feeder_fault.py out/
```

Run it from this folder with this branch of networkx installed
(`pip install -e .` at the repository root). It takes a few seconds and
writes five figures to `out/`, the last one being the console output.

## Limits

- Topology only: there is no load flow, so a tie that restores supply may
  still overload a feeder or drop the voltage too far.
  `../pandapower_compare` checks this on a real MV grid.
- One tie per restoration. Splitting the interrupted buses over several
  ties is not tried.
