# Building-as-Code

An open BIM platform where the brief is the source code, each discipline is a compiler, the
model is a build output, and every change is a run that the engines verify and a licensed
engineer signs.

This repository holds the first working slice: the **aecpipe** engine (geotechnics, structural
FEA, Eurocode / NTC 2018 checks), an **API** that stores every run as a commit, an **MCP server**
so AI clients can run and change designs, **IFC 4.3 export** with the checks on every element, and
a **web app** to edit the brief, look at the building in 3D, filter the checks, compare runs and
sign one off.

> Status: early prototype. Results are for review by the engineers of record and are not a
> substitute for professional design. Architecture and MEP compilers are not built yet.

## What works today

| Part | What it does |
| --- | --- |
| `engine/` | Site category, liquefaction screening, isolated footings (EC7 DA1/2/3, NTC 2018, ASD), settlement and consolidation, 3D RC frame in OpenSeesPy with dynamic soil springs, modal and lateral-force seismic analysis, EC2/EC8 member checks, Revit and PLAXIS outputs |
| `api/` | `POST /api/runs` validates the intent and runs the engine; each run has a parent, an intent hash and a bundle hash; `GET /api/diff` compares two runs; `POST /api/runs/{id}/sign` refuses failing checks and review items without a note; `GET /api/runs/{id}/model.ifc` exports IFC 4.3 |
| `api/bac_api/mcp_server.py` | MCP server (`bac-mcp`) on the same run store: 11 tools to run, change, query, compare and export designs. No signing tool |
| `web/` | Brief form, 3D model coloured by verified utilisation, checks table, calculation report, run history with diffs, engineer sign-off |
| `preview/` | Precomputes 144 variants so the web app can run as a static demo with no server |

## Run it

Python 3.10+ and Node 20+.

```bash
pip install -e engine -e "api[test]"
uvicorn bac_api.main:app --reload          # API on http://127.0.0.1:8000

cd web
npm install
npm run dev                                # app on http://localhost:5173, /api proxied to :8000
```

One-process mode: `cd web && npm run build`, then the API also serves the app at
http://127.0.0.1:8000/.

Tests:

```bash
pytest engine/tests api/tests
```

## Static preview

```bash
python preview/make_variants.py            # 144 engine runs, a few minutes
cd web && npm run build:preview && cd ..
python preview/pack.py                     # copies the variants into web/dist-preview/data
```

`web/dist-preview` is then a static site. In it you can change storeys (3 to 8), seismic ag
(0.05 to 0.30 g), soil profile and column size; other inputs need the live engine.

## IFC 4.3 export

`GET /api/runs/{id}/model.ifc` (or the cube button in the web app's toolbar) writes an IFC4X3 file
with IfcOpenShell: storeys, the structural grid, columns, beams, slabs and pad footings as extruded
solids, concrete grades, standard `Pset_*Common` and `Qto_*BaseQuantities` sets, and reinforcement.
Every element also carries a **`BaC_Verification`** property set:

| Property | Example |
| --- | --- |
| `RunId`, `BundleHash`, `IntentHash` | the run the element came from, so the file can be traced back to its checks |
| `Result`, `MaxUtilisation` | worst result and highest verified utilisation of the element's checks |
| `GoverningCheck`, `ChecksCount` | e.g. `EC2-COLUMN-NM-BIAXIAL: Biaxial N–M capacity` |
| `SignedBy` | set once an engineer has signed the run |

The project holds a `BaC_Run` set with the change note, author, code, approach and, once signed,
the signer, registration and seal. The tests reopen the file and validate it against the schema.

## MCP server: let an AI agent design

`bac-mcp` exposes the engine to any MCP client (Claude Code, Claude Desktop, Cursor, others). It
uses the same run store as the API (`BAC_DATA`), so every run an agent makes appears in the web
app's history with its parent, change note and an "AI agent" label.

| Tool | What it does |
| --- | --- |
| `list_examples`, `get_example` | sample intents to start from |
| `validate_intent` | check an intent without running the engine |
| `run_design` | run the engine on a full intent; returns counts, the governing check and issues grouped by rule |
| `propose_change` | child run of an existing run with dotted-path edits, e.g. `{"site.seismic.ag_g": 0.25, "building.columns[1].b": 0.5}`, plus what changed |
| `list_runs`, `get_run` | the history, and one run's summary |
| `query_checks`, `get_element` | filter checks by result, rule or element; one element with its design and checks |
| `diff_runs` | intent changes, count changes, results that changed (new failures first), resized footings |
| `export_ifc` | write the run's IFC 4.3 model and return its path |

There is **no signing tool**: agents propose, the engines verify, and only a licensed engineer
signs, in the web app.

Claude Code picks up [`.mcp.json`](.mcp.json) in this folder after `pip install -e engine -e api`;
without `BAC_DATA`, the server and the API both use `data/` at the repo root.
For Claude Desktop, add this to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "building-as-code": {
      "command": "bac-mcp",
      "env": { "BAC_DATA": "/absolute/path/to/building-as-code/data" }
    }
  }
}
```

`bac-mcp --http --port 8001` serves streamable HTTP instead of stdio.

## How a run flows

1. The **intent** (project JSON) is validated: grids, storeys, column ranges, soil layers, seismic data.
2. The **engine** runs site checks, a fixed-base analysis, footing design, a second analysis on soil
   springs, re-verification and every member check.
3. The API stores a **bundle**: the intent, the analysed geometry, every check, the report, with SHA-256 hashes.
4. The web app shows it; a **diff** against the parent run shows what changed and why.
5. An engineer **signs**: possible only with no failing checks and a note on every review item. The
   seal is a SHA-256 of the sign-off record, which includes the bundle hash.

## Licence

| Part | Licence | Why |
| --- | --- | --- |
| `engine/`, `preview/`, rule packs | [Apache-2.0](LICENSE) | Permissive with a patent grant, so firms and tools can embed the engine |
| `api/`, `web/` | [AGPL-3.0-or-later](api/LICENSE) | Anyone who runs a modified copy of the platform as a service must publish their changes |

Apache-2.0 code can be used inside the AGPL server; the reverse is not allowed. Certified rule
packs and validation dossiers are not part of this repository.
