# Stylised replay of the 28 April 2025 Iberian blackout

This study reproduces the *mechanism* of the Iberian blackout with
pandapower and the grid features on this branch (`read_cgmes` with the DC
side, and the attack-path functions). It is not a reconstruction of the
real event: the grid is a stylised 15-node 400 kV model with illustrative
values, because the real Iberian grid model is not public.

What comes from the ENTSO-E Expert Panel final report (20 March 2026):
the sequence and names of the first events (Granada 400/220 kV
transformer, Badajoz PV and thermo-solar, wave of further trips, AC ties
to France on out-of-step, HVDC last), the ~2.5 GW lost before loss of
synchronism, and the recommendations tested here (dynamic voltage control
for renewables, automatic shunt reactors, reactive performance of
conventional units, protection settings).

What is chosen to make the model behave like that: line lengths, demand,
generation, reactive limits, protection settings, and the 2.5 GW
separation rule. The first two trip settings are set so the first trips
happen where the report says they did; what follows from there (the
voltage rising with each trip until no operating point exists) comes out
of the load flows.

## Files

- `iberia_model.py`: the stylised network and a load-flow loop with reactive
  limits (PV/PQ switching on the stable branch) and optional renewable Q(V).
- `iberia_cgmes.py`: exports the model to CGMES with PowSyBl, adding the
  INELFE HVDC link as a VSC link.
- `iberia_blackout.py`: runs the cascade, the same event with the
  recommendations, the separation (networkx on the CGMES graph), the island
  frequency (single-mass model with six load-shedding stages), and the
  trip-propagation graph analysed with `cheapest_attack_paths`,
  `choke_points` and `defense_cut`, whose result is checked in pandapower.

## Run

```
pip install pandapower pypowsybl matplotlib
python iberia_blackout.py out/
```

Run it from this folder with this branch of networkx installed
(`pip install -e .` at the repository root). It takes a few minutes and
writes five figures, the CGMES files and `results.json` to `out/`.

## Limits

- Quasi-static: a sequence of AC load flows, no electromechanical dynamics,
  no oscillations, no converter controls.
- Plants are aggregated per region (split into four units with spread
  settings), so trips come in larger steps than on the day.
- The island frequency model lumps the final trip wave at the moment of
  separation, so the collapse is faster than the seconds it took on the day.
- The trip-propagation graph is first order: an edge means one trip alone
  pushes another plant over its setting from the post-event state. It
  captures how the cascade starts, not the combined effect of many trips.
