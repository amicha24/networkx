# Attack paths in a DSO / DER / EV-charging network

`attack_model.py` holds an illustrative attack graph: 19 assets in six
zones (outside, enterprise IT, DMZ, control centre, substation, DER and EV
charging) and 26 attacker moves. Each move has an attacker effort, a
success probability, a defence and the defence's hardening cost. **All
values are made-up units on a 1-10 scale, chosen for illustration. They
are not measured or taken from a real utility.**

`attack_simulation.py` runs the `attack_paths` functions on it:

- `cheapest_attack_paths` and `most_likely_attack_paths` from the two
  entries (Internet, a contractor laptop) to five targets.
- `choke_points` to the bay controller, from the Internet alone and from
  both entries.
- `blast_radius` of the SCADA server.
- `defense_cut` for the protection relay and the bay controller, on edges
  and on nodes, and for all five targets. The cheapest paths are then
  recomputed with the chosen defences in place.

## Run

```
pip install matplotlib
python attack_simulation.py out/
```

Run it from this folder, since it imports `attack_model.py`, with this
branch of networkx installed (`pip install -e .` at the repository root).
It takes a few seconds and writes four figures to `out/`, the last one
being the console output.

## Limits

- Every move needs only its source asset. Moves that need two footholds
  at once (AND conditions) are not modelled.
- A defence blocks its move completely. Partial mitigation is not
  modelled.
