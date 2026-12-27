# Building-as-Code

An open BIM platform where the brief is the source code, each discipline is a compiler, the
model is a build output, and every change is a run that the engines verify and a licensed
engineer signs.

The pipeline today: **GIS** (the plot from OpenStreetMap or CARTO, or drawn; the ground and its
soil profile) → **Architecture** (a browser editor for the massing, storeys, grid and cores) →
**Structural** (the frame generated from the architecture, analysed and checked to NTC 2018 /
Eurocodes, with the footings you size verified against the soil) → **exports** to IFC 4.3, BCF,
Revit, DWG/DXF, PDF, glTF/OBJ/FBX/3DS and schedules. MEP and rendering come later.

> Status: early prototype. Results are for review by the engineers of record and are not a
> substitute for professional design.

## What works today

| Part | What it does |
| --- | --- |
| `engine/aecpipe/architecture.py` | Site geometry (WGS84 → site metres), per-edge setbacks, building frame on the plot, grid auto-fit, the grid bays inside any footprint (L, U, T shapes), planning and coordination checks |
| `engine/aecpipe/flow.py` | Design run: 3D RC frame in OpenSeesPy on fixed supports (modal analysis condensed exactly to the floor diaphragms), lateral-force seismic analysis, EC2/EC8 member checks, drift and θ, actions at every column base, then the geotechnical validation |
| `engine/aecpipe/geotech/` | Ground category from Vs, liquefaction screening, shallow footing verification (EC7 DA1/2/3, NTC 2018, ASD: bearing drained and undrained, sliding, eccentricity, settlement with consolidation, weak layers), angular distortion |
| `api/` | Runs stored as commits (parent, intent and bundle hashes), diffs, engineer sign-off, site lookups on OpenStreetMap and CARTO (`/api/site/*`) and every export (`/api/runs/{id}/export/{fmt}`) |
| `api/bac_api/mcp_server.py` | MCP server (`bac-mcp`) for AI agents: find a site, run, change, query, compare and export designs. No signing tool |
| `web/` | The pipeline as the app: GIS stage, architecture editor with 3D massing, structural stage with 3D model, checks, foundations and report, run history with diffs, sign-off, export menu |
| `revit-addin/` | Revit add-in (2024–2026) that builds a run as native Revit elements and exports DWG |
| `preview/` | 216 precomputed variants so the web app runs as a static demo with no server |

## Run it

**Windows:** install Python 3.12 and Node.js once, then double-click `start-windows.cmd`. It sets everything
up and opens the app. The structural solver on Windows needs exactly Python 3.12.

```powershell
winget install -e --id Python.Python.3.12
winget install -e --id OpenJS.NodeJS.LTS
```

**Linux and macOS:** Python 3.10+ and Node 20+.

```bash
pip install -e engine -e "api[test]"
uvicorn bac_api.main:app --reload          # API on http://127.0.0.1:8000

cd web
npm install
npm run dev                                # app on http://localhost:5173, /api proxied to :8000
```

One-process mode: `cd web && npm run build`, then the API also serves the app at http://127.0.0.1:8000/.

Optional, for more export formats: `apt install assimp-utils` (FBX, 3DS) and
[ODA File Converter](https://www.opendesign.com/guestfiles/oda_file_converter) (DWG; set
`BAC_ODA_CONVERTER` to its path).

Tests: `pytest engine/tests api/tests`.

## GIS: the plot from OpenStreetMap or CARTO

**OpenStreetMap** works without an account. The API geocodes the address with
[Nominatim](https://nominatim.org) and fetches the building outlines and land areas (landuse,
plots, sites) around it with the [Overpass API](https://overpass-api.de); the site plan uses the
OpenStreetMap tiles. The API follows the usage policies (a User-Agent with a contact, one Nominatim
request per second, answers cached); for heavier use, point it at your own instances:

| Variable | Value |
| --- | --- |
| `OSM_CONTACT` | an e-mail or URL for the User-Agent (please set it) |
| `OSM_NOMINATIM_URL` | default `https://nominatim.openstreetmap.org` |
| `OSM_OVERPASS_URL` | default `https://overpass-api.de/api/interpreter` |

Data © OpenStreetMap contributors, under the Open Database Licence (ODbL).

**CARTO** is optional. Set these on the API server (never in the browser):

| Variable | Value |
| --- | --- |
| `CARTO_API_BASE_URL` | your workspace's API base URL, from CARTO → Developers (e.g. `https://gcp-europe-west1.api.carto.com`) |
| `CARTO_API_TOKEN` | an API access token with the **SQL** and **LDS** APIs allowed |
| `CARTO_CONNECTION` | default `carto_dw` (CARTO Data Warehouse, BigQuery) |
| `CARTO_BUILDINGS_TABLE` | default `bigquery-public-data.overture_maps.building` (Overture Maps) |
| `CARTO_PARCELS_TABLE`, `_GEOM`, `_ID` | optional: your own parcel or cadastral table on the same connection |

With either source, the GIS stage finds the address, lists the building outlines and plots around
it, and lets you use one as the **plot** (the building keeps its shape and is centred in the
buildable area) or as the **footprint** (with a grid fitted to it). You can also draw the plot on
the map, or upload GeoJSON, KML or DXF. Setbacks are per edge; height, coverage and FAR limits
become checks. Overture building data is © OpenStreetMap contributors and others (ODbL).

## Ground and geotechnical validation

The GIS stage holds the site's **soil profile** (layers with γ, φ′, c′, cu, E, Vs, N60, and the
groundwater depth), the **design approach** (NTC 2018, EC7 DA1/DA2/DA3, ASD) and the settlement
limit. With a profile, every run:

- classifies the ground from Vs,eq (NTC 2018 §3.2.2 / EN 1998-1 §3.1.2), or flags a different
  category you typed in;
- screens the site for liquefaction (NTC 2018 §7.11.3.4.2);
- verifies each footing you sized for bearing (drained, and undrained in clay), sliding,
  eccentricity, settlement (elastic and consolidation), no uplift under quasi-permanent loads and
  weaker layers within 2B, and checks the angular distortion between neighbours (1/500).

The Foundations tab shows the result for each footing next to its actions; resize one there and run
again. Without a soil profile the footings are flagged for the geotechnical engineer, with their actions.

## Architecture editor

In the plan: drag footprint corners (they snap to grid lines and square corners), click **+** on an
edge to add one, double-click a corner to remove it; drag grid bubbles to move grid lines; drag
stair and lift cores and resize them. Presets give a rectangle, L, U or T, or fill the buildable
area. Storeys have heights and uses (residential, office, retail …), which set the imposed loads.
Areas, coverage, FAR, setbacks, height, grid coverage and core clashes are checked as you edit, and
the 3D massing view shows the building on its plot. The structure is generated from this: columns at
the corners of the grid bays the footprint covers, beams on their edges, slabs on the bays.

## Exports

| Format | Contents | How you get it |
| --- | --- | --- |
| **IFC 4.3** | Site with the plot, georeferenced (UTM `IfcMapConversion`, true north, latitude / longitude); storeys; floor slabs with core openings, envelope and core walls, one space per storey with net area; columns, beams, pedestals, pad footings; `Pset_*Common`, `Qto_*`, reinforcement and `BaC_Verification` (run, hashes, result, utilisation, governing check, signer) | Export menu, `GET /api/runs/{id}/export/ifc`, or the MCP tool `export_run` |
| **BCF 2.1** | One topic per failing or review rule, pointing at the elements by IFC GlobalId, with a viewpoint on the worst one | Export menu: open it in BIMcollab, Solibri, Revit or Navisworks next to the IFC |
| **RVT** | Native Revit levels, grids, structural columns and beams (one type per section), floors, walls, footings, rooms and survey point | Export menu → *Revit import*, then **Import run** in the Revit add-in (`revit-addin/`), then save as .rvt |
| **DXF** | Site plan, foundation plan, a plan per storey, section and elevation: model space in metres plus an A3 paper-space layout per sheet, on named layers | Export menu |
| **DWG** | The same drawings | Export menu when ODA File Converter is on the server; or **Export DWG** in the Revit add-in |
| **PDF / PNG** | The drawing set on A3 sheets with a title block | Export menu |
| **glTF, OBJ, FBX, 3DS** | One mesh per element, a material per kind; Y-up (3DS Z-up) | Export menu (FBX and 3DS need Assimp) |
| **Excel / CSV** | Areas by storey and use; column, beam, slab, wall and footing schedules; concrete by grade with a reinforcement estimate; foundation actions; every check | Export menu |
| **JSON / Markdown** | The full run bundle; the calculation report | Export menu |

All exports carry the run id, and IFC, BCF and Revit use the same element ids, so an issue in BCF,
an element in IFC and a family instance in Revit (its *Mark*) can be traced to the same check.

## Revit add-in

See [revit-addin/README.md](revit-addin/README.md). It reads the *Revit import* file of a run and
builds it with the metric library families (`M_Concrete-Rectangular-Column`,
`M_Concrete-Rectangular Beam`, `M_Footing-Rectangular`), puts the element id in *Mark* and the check
result in *Comments*, and sets the survey point. **Export DWG** writes every plan view to DWG.

## MCP server: let an AI agent design

`bac-mcp` exposes the platform to any MCP client (Claude Code, Claude Desktop, Cursor, others). It
uses the same run store as the API (`BAC_DATA`), so every run an agent makes appears in the web
app's history with its parent, change note and an "AI agent" label.

| Tool | What it does |
| --- | --- |
| `list_examples`, `get_example` | sample intents to start from |
| `find_site` | geocode an address with OpenStreetMap (default) or CARTO; list building outlines and plots around it |
| `apply_site` | set a polygon as the plot (building centred on it) or as the footprint (grid fitted), as a child run |
| `validate_intent` | check an intent without running the engine |
| `run_design` | run the engine on a full intent; returns counts, the governing check, issues grouped by rule, massing figures |
| `propose_change` | child run with dotted-path edits, e.g. `{"site.seismic.ag_g": 0.25, "structure.columns[1].b": 0.5}` |
| `list_runs`, `get_run` | the history, and one run's summary |
| `query_checks`, `get_element` | filter checks; one element with its design, actions and checks |
| `diff_runs` | intent changes, count changes, results that changed (new failures first), changed footings |
| `list_export_formats`, `export_run`, `export_ifc` | write any export and return its path |

There is **no signing tool**: agents propose, the engines verify, and only a licensed engineer
signs, in the web app. Claude Code picks up [`.mcp.json`](.mcp.json); for Claude Desktop:

```json
{ "mcpServers": { "building-as-code": { "command": "bac-mcp", "env": { "BAC_DATA": "/path/to/data" } } } }
```

## Static preview

```bash
python preview/make_variants.py            # 144 engine runs, about 6 minutes on 2 cores
cd web && npm run build:preview && cd ..
python preview/pack.py                     # groups the variants into web/dist-preview/data
```

`web/dist-preview` is a static site. Its presets (storeys 3–8, ag 0.05–0.30 g, soil profile: sand
over clay or soft clay over sand, column size) give engine results; the GIS stage and the editor
work fully, and other edits show what needs the live engine.

## How a run flows

1. The **intent** (`bac.intent/2`: site, architecture, structure) is validated.
2. The **engine** checks the architecture against the plot and its rules, builds the frame on the
   bays the footprint covers, analyses it on fixed supports, checks every member, and verifies the
   site and the footings against the soil profile.
3. The API stores a **bundle**: the intent, the analysed geometry, every check, the foundation
   actions and the report, with SHA-256 hashes.
4. The web app shows it; a **diff** against the parent run shows what changed and why.
5. An engineer **signs**: possible only with no failing checks and a note on every review item. The
   seal is a SHA-256 of the sign-off record, which includes the bundle hash.

The first prototype's full pipeline (footing design, soil springs, PLAXIS scripts) stays in
`engine/aecpipe/pipeline.py` with the `engine/examples/legacy` sample.

## Licence

| Part | Licence | Why |
| --- | --- | --- |
| `engine/`, `preview/`, `revit-addin/`, rule packs | [Apache-2.0](LICENSE) | Permissive with a patent grant, so firms and tools can embed them |
| `api/`, `web/` | [AGPL-3.0-or-later](api/LICENSE) | Anyone who runs a modified copy of the platform as a service must publish their changes |

Apache-2.0 code can be used inside the AGPL server; the reverse is not allowed.
