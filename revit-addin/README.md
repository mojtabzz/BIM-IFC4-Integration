# Building-as-Code for Revit

Builds a Building-as-Code run as native Revit elements, so the model can be saved as .rvt, and
exports plan views to DWG.

## Build

Windows, .NET 8 SDK:

```powershell
cd revit-addin
dotnet build -c Release
```

The Revit API reference assemblies come from NuGet (`Nice3point.Revit.Api.*`), so Revit itself is
not needed to build. You get two builds:

| Revit | Folder |
| --- | --- |
| 2024 (.NET Framework 4.8) | `bin/Release/net48/` |
| 2025, 2026 (.NET 8) | `bin/Release/net8.0-windows/` |

## Install

Copy `BuildingAsCode.addin` and the DLLs of the matching build (`BuildingAsCode.Revit.dll`, plus
`System.Text.Json*.dll` and its dependencies for Revit 2024) to

```
%AppData%\Autodesk\Revit\Addins\<version>\
```

Start Revit: a **Building-as-Code** tab appears with two buttons.

## Use

1. In the web app, open a run and choose **Export → Revit import (add-in)**. You get
   `<project>-<run>.bac-revit.json`.
2. In Revit, open a project from the metric template (it has the metric families loaded, or the add-in
   loads them from Revit's library folder) and click **Import run**.
3. The add-in creates, in this order: levels, grids, the survey point, structural columns and beams
   (one type per section, e.g. `500 x 500mm`), floors with the core openings, envelope and core walls,
   isolated footings and rooms. Each element gets the run's element id in **Mark** (e.g. `C-A1-S1`) and
   its check result in **Comments**, so it can be traced back to the run, the IFC and the BCF issues.
4. Save the document as .rvt.
5. **Export DWG** writes every floor and structural plan view to DWG (AutoCAD 2018) in
   `Documents\Building-as-Code DWG`.

Each step runs in its own transaction; if one fails (for example a missing family), the others still
run and the final dialog says what was skipped and why.

## Notes

- Footings are sized by the user. With a soil profile on the site, the run verifies them, and Comments carry the result and settlement.
- Cores are modelled as architectural walls, not shear walls.
- Units in the import file are metres; the add-in converts to Revit's internal feet.
