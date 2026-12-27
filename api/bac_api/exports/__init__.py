"""Every export of a run, behind one registry: GET /api/runs/{id}/export/{fmt}.

| fmt   | what                                                        | opens in                                  |
|-------|-------------------------------------------------------------|-------------------------------------------|
| ifc   | IFC 4.3, architecture + structure, georeferenced            | Revit, Archicad, Qonic, BIMcollab, Solibri |
| bcf   | BCF 2.1 issues from failing and review checks               | BIMcollab, Solibri, Revit, Navisworks      |
| revit | Revit import file for the add-in (native RVT elements)      | Revit + revit-addin                        |
| dxf   | 2D drawings: model space + A3 paper-space layouts           | AutoCAD, BricsCAD, DraftSight, LibreCAD    |
| dwg   | the same drawings as DWG (needs ODA File Converter)         | AutoCAD                                    |
| pdf   | the drawing set, A3 sheets                                  | any                                        |
| png   | the drawing set as images (zip)                             | any                                        |
| glb   | glTF binary 3D model                                        | Blender, Twinmotion, Unreal, web viewers   |
| obj   | OBJ + MTL (zip)                                             | 3ds Max, Lumion, SketchUp, Rhino           |
| fbx   | FBX (needs Assimp)                                          | 3ds Max, Lumion, Enscape, Unreal, Unity    |
| 3ds   | 3DS (needs Assimp)                                          | 3ds Max and older tools                    |
| xlsx  | quantities and schedules                                    | Excel, LibreOffice, Google Sheets          |
| csv   | the same tables as CSV (zip)                                | any                                        |
| json  | the full run bundle                                         | scripts, MCP clients                       |
| md    | the calculation report                                      | any                                        |
| all   | every available format (zip)                                |                                            |
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from typing import Callable

from .geometry import RunGeometry, build_geometry

Writer = Callable[[RunGeometry, dict, dict | None], bytes]


def _ifc(G, rec, sig):
    from .ifc import _Writer

    return _Writer(G, rec, sig).write().to_string().encode("utf-8")


def _need(mod: str, fn: str):
    def w(G, rec, sig):
        import importlib

        return getattr(importlib.import_module(f"{__name__}.{mod}"), fn)(G)
    return w


def _revit(G, rec, sig):
    from .revit import to_json

    return to_json(G, rec)


FORMATS: dict[str, dict] = {
    "ifc": {"label": "IFC 4.3 model", "group": "BIM", "ext": ".ifc", "mime": "application/x-step", "write": _ifc},
    "bcf": {"label": "BCF 2.1 issues", "group": "BIM", "ext": ".bcf", "mime": "application/zip", "write": _need("bcf", "to_bcf")},
    "revit": {"label": "Revit import (add-in)", "group": "BIM", "ext": ".bac-revit.json", "mime": "application/json", "write": _revit},
    "dxf": {"label": "DXF drawings", "group": "2D documentation", "ext": ".dxf", "mime": "application/dxf", "write": _need("drawings", "to_dxf")},
    "dwg": {"label": "DWG drawings", "group": "2D documentation", "ext": ".dwg", "mime": "application/acad", "write": _need("drawings", "to_dwg")},
    "pdf": {"label": "PDF sheets (A3)", "group": "2D documentation", "ext": ".pdf", "mime": "application/pdf", "write": _need("drawings", "to_pdf")},
    "png": {"label": "PNG sheets (zip)", "group": "2D documentation", "ext": "-sheets.zip", "mime": "application/zip", "write": _need("drawings", "to_png_zip")},
    "glb": {"label": "glTF (GLB)", "group": "3D", "ext": ".glb", "mime": "model/gltf-binary", "write": _need("meshes", "to_glb")},
    "obj": {"label": "OBJ + MTL (zip)", "group": "3D", "ext": "-obj.zip", "mime": "application/zip", "write": _need("meshes", "to_obj_zip")},
    "fbx": {"label": "FBX", "group": "3D", "ext": ".fbx", "mime": "application/octet-stream", "write": _need("meshes", "to_fbx")},
    "3ds": {"label": "3DS", "group": "3D", "ext": ".3ds", "mime": "application/x-3ds", "write": _need("meshes", "to_3ds")},
    "xlsx": {"label": "Quantities and schedules (Excel)", "group": "Data", "ext": ".xlsx",
             "mime": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "write": _need("schedules", "to_xlsx")},
    "csv": {"label": "Schedules as CSV (zip)", "group": "Data", "ext": "-csv.zip", "mime": "application/zip", "write": _need("schedules", "to_csv_zip")},
    "json": {"label": "Run bundle (JSON)", "group": "Data", "ext": ".bundle.json", "mime": "application/json",
             "write": lambda G, rec, sig: json.dumps(G.bundle, ensure_ascii=False).encode("utf-8")},
    "md": {"label": "Calculation report (Markdown)", "group": "Data", "ext": ".md", "mime": "text/markdown",
           "write": lambda G, rec, sig: G.bundle["report_md"].encode("utf-8")},
}


def availability() -> dict[str, dict]:
    from .drawings import DWG_HELP, cairo_lib, dwg_converter
    from .meshes import assimp

    out = {k: {"available": True, "note": ""} for k in FORMATS}
    if not dwg_converter():
        out["dwg"] = {"available": False, "note": DWG_HELP}
    try:
        cairo_lib()
    except ImportError:
        for k in ("pdf", "png"):
            out[k] = {"available": False, "note": "needs the cairo library on the server (pip install pycairo)"}
    if not assimp():
        for k in ("fbx", "3ds"):
            out[k] = {"available": False, "note": "needs Assimp on the server (apt install assimp-utils)"}
    return out


def catalogue() -> list[dict]:
    av = availability()
    return [{"fmt": k, "label": v["label"], "group": v["group"], "ext": v["ext"], **av[k]} for k, v in FORMATS.items()] + \
           [{"fmt": "all", "label": "Everything (zip)", "group": "All", "ext": "-all.zip", "available": True, "note": ""}]


def filename(project: str, rid: str, fmt: str) -> str:
    base = re.sub(r"[^\w\-]+", "-", project).strip("-") or "model"
    ext = FORMATS[fmt]["ext"] if fmt in FORMATS else "-all.zip"
    return f"{base}-{rid}{ext}"


def render(bundle: dict, record: dict, signature: dict | None, fmt: str) -> tuple[bytes, str]:
    """(bytes, mime) of one export; RuntimeError with a readable message if it cannot be made here."""
    G = build_geometry(bundle, record)
    if fmt == "all":
        out = io.BytesIO()
        av = availability()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for k, spec in FORMATS.items():
                if not av[k]["available"]:
                    z.writestr(f"{k.upper()}-NOT-INCLUDED.txt", av[k]["note"] + "\n")
                    continue
                z.writestr(filename(G.project, G.run_id, k), spec["write"](G, record, signature))
        return out.getvalue(), "application/zip"
    if fmt not in FORMATS:
        raise KeyError(fmt)
    return FORMATS[fmt]["write"](G, record, signature), FORMATS[fmt]["mime"]
