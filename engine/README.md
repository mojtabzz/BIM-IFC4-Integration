# aecpipe — building design pipeline (geotechnics → structure → Revit)

One project JSON in; out come the code checks, member and footing schedules, the PLAXIS model, the
Revit build spec and script, and the project file for the audit portal. Codes: NTC 2018 / Eurocodes
(EC0, EC2, EC7, EC8), with an ASD option for geotechnics.

```
pip install -e .            # Python 3.10+, installs openseespy and numpy
aecpipe examples/riverside.json -o out
pytest                      # 20 tests against hand calculations and closed-form results
```

## What runs

| Step | Module | Codes / methods |
|---|---|---|
| Ground category, topography, liquefaction screening | `geotech/site.py` | NTC 2018 §3.2.2, Tab. 3.2.III; §7.11.3.4.2 |
| Soil profile, effective stresses | `geotech/soil.py` | — |
| Bearing (drained + undrained), sliding, eccentricity | `geotech/bearing.py`, `geotech/shallow.py` | EN 1997-1 §6.5.2–6.5.4, Annex D; NTC 2018 §6.4.2.1 (A1+M1+R3); EC7 DA1/DA2/DA3; ASD |
| Settlement (Boussinesq + oedometric + consolidation), time, ks | `geotech/settlement.py` | EN 1997-1 §6.6, Annex F/H |
| Footing sizing loop, angular distortion | `geotech/shallow.py`, `pipeline.py` | Annex H (1/500) |
| Dynamic footing springs for the seismic model | `geotech/settlement.py` | Gazetas (1991); G/G0 per EN 1998-5 Table 4.1 |
| Earth pressure (Rankine, Coulomb, K0), uplift (UPL) | `geotech/earth_pressure.py`, `geotech/site.py` | EN 1997-1 §2.4.7.4 |
| Pile axial resistance (preliminary) | `geotech/piles.py` | EN 1997-1 §7.6.2.3 / NTC 2018 §6.4.3.1.1, ξ factors |
| PLAXIS material sets (MC + HS estimate) and script | `geotech/plaxis.py` | plxscripting Remote Scripting |
| Frame model from grids/levels/sections, tributary slab loads | `structure/model.py` | two-way 45° distribution |
| Linear static + modal analysis | `structure/solver.py` | OpenSeesPy, rigid diaphragms, cracked stiffness |
| Lateral force method, accidental torsion | `structure/seismic.py` | EN 1998-1 §4.3.3.2; NTC 2018 §3.2.3 spectrum |
| Combinations | `codes.py` | EN 1990 (6.10), (6.12b); NTC 2018 §2.5.3; Ex ± 0.3Ey |
| Drift (DLS) and θ (P-Δ) | `structure/seismic.py` | EN 1998-1 §4.4.3.2, §4.4.2.2 |
| Beam flexure, shear, span/depth; column biaxial N–M, νd, slenderness | `structure/design_ec2.py` | EN 1992-1-1 §6.1, §6.2, §7.4.2, §5.8; EN 1998-1 §5.4.3 |
| ETABS model build / run / results | `structure/etabs.py` | CSI API (COM) |
| Materials (every grade) with Revit structural assets | `materials.py` | EN 1992 Table 3.1, NTC §11.3.2, EN 1993 Table 3.1, EN 338, EN 14080 |
| Revit build spec, Revit API script, MCP verification plan | `revit/` | Revit 2023+ API |

## Project input

See `examples/riverside.json`: `project` (code), `site` (seismic ag/F0/Tc*, q, slope), `soil_profile`
(layers with γ, φ', c', cu, E, Cc/Cr/e0/OCR, Vs, N60), `geotech.approach` (`NTC2018`, `EC7-DA1`,
`EC7-DA2`, `EC7-DA3`, `ASD`), `foundations` (depth, settlement limit, B max, pile alternative),
`materials` (foundation concrete, Revit library), `building` (grids, storey heights, column sections per
storey range, beam section, slab, loads, wind level forces), `revit` (family names, level names).

## Outputs (`out/`)

- `summary.md` — outcome, seismic action, footing schedule, soil–structure interaction, items needing attention
- `checks.csv` — every check: rule, element, measured, required, result, utilisation, clause
- `results.json` — modal, seismic forces, footings (static ks and dynamic springs), member design
- `portal_project.json` — import into the Project Audit Portal (Import / export tab)
- `revit/revit_build_spec.json` — materials, family types, levels, grids, elements, parameters to write (MCP input)
- `revit/build_revit_model.py` — run in pyRevit / Dynamo / RevitPythonShell to build the model
- `revit/mcp_verification.json` — read checks for the Revit MCP server after the build, and writes by Mark
- `plaxis/plaxis_materials.json`, `plaxis/plaxis_model_F-xx.py` — governing footing, axisymmetric
- `etabs/run_etabs.py` — rebuild and run the same model in ETABS

## Revit and the MCP server

The build spec is tool-neutral. Today the deterministic way to create elements is the Revit API script
(the Nonica connector linked to Claude can read and edit parameters but does not create elements;
Autodesk's Revit 2027 MCP server adds write tools). After the build, Claude uses the MCP server's read
tools to check counts, marks and materials against `mcp_verification.json`, and writes design results
by Mark when the design changes. Family names default to the metric library
(`M_Concrete-Rectangular-Column`, `M_Concrete-Rectangular Beam`, `M_Footing-Rectangular`); change
them in the `revit` block of the input if your template differs.

## Tested here vs. to verify on your workstation

Tested (20 automated tests + the example run): every geotechnical calculation, combinations,
spectra, OpenSees analysis (equilibrium, fixed-end moments), EC2 design formulas, the pipeline.

Not executable here — no licences in this environment — so verify on first run:
- `structure/etabs.py` (CSI API calls follow the ETABS v18+ OAPI; check signatures against your version's CHM).
- `revit/build_revit_model.py` (Revit 2023+ API; parses as Python, not yet run inside Revit).
- `plaxis_model_*.py` (plxscripting; property names differ between PLAXIS versions — the script lists any it could not set).
- ASDIP Foundation has no public API: use the footing schedule as its input, or SAFE / S-FOUNDATION for automation.

## Not yet covered

Footing punching/flexure (EC2 §6.4), second-order moments in slender columns (flagged, not computed),
capacity design and joint shear (EC8 §4.4.2.3, §5.5.3), slab design, walls/cores, modal response
spectrum analysis, footing-to-footing stress interaction (use PLAXIS 3D), steel and timber member design.

All results are for review and signature by the engineers of record.
