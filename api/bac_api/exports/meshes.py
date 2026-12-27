"""3D exports for renderers and DCC tools: glTF binary (GLB), OBJ + MTL, FBX and 3DS.

One mesh per element, named by its id, with a material per kind. GLB, OBJ and FBX are Y-up (the
convention of glTF, Blender, Lumion, Twinmotion and Unreal importers); 3DS is Z-up (3ds Max). FBX and
3DS are converted from the same scene with Assimp (`assimp` on the PATH, e.g. apt install assimp-utils).
"""
from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

import numpy as np
import trimesh
from shapely.geometry import Polygon

from .geometry import RunGeometry

COLOURS = {   # RGBA 0-255 per kind
    "column": (150, 150, 150, 255), "pedestal": (150, 150, 150, 255), "beam": (170, 170, 170, 255),
    "slab": (205, 205, 200, 255), "footing": (125, 125, 125, 255), "wall": (232, 228, 218, 255),
    "core-wall": (185, 185, 185, 255),
}
Y_UP = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], float)   # (x, y, z) -> (x, z, -y)


def scene(G: RunGeometry, y_up: bool = True) -> trimesh.Scene:
    sc = trimesh.Scene()
    mats = {k: trimesh.visual.material.PBRMaterial(name=k.replace("-", "_"), baseColorFactor=c, metallicFactor=0.0,
                                                  roughnessFactor=0.9) for k, c in COLOURS.items()}
    for e in G.elements:
        if e.kind not in COLOURS:
            continue
        poly = Polygon(e.profile, e.holes or None)
        if not poly.is_valid or poly.area <= 0:
            continue
        m = trimesh.creation.extrude_polygon(poly, height=float(e.depth))
        m.apply_transform(e.matrix)
        if y_up:
            m.apply_transform(Y_UP)
        m.visual = trimesh.visual.TextureVisuals(material=mats[e.kind])
        m.metadata["name"] = e.id
        sc.add_geometry(m, node_name=e.id, geom_name=e.id)
    return sc


def to_glb(G: RunGeometry) -> bytes:
    return scene(G).export(file_type="glb")


def to_obj_zip(G: RunGeometry, y_up: bool = True) -> bytes:
    text, extra = trimesh.exchange.obj.export_obj(scene(G, y_up), include_color=True, include_texture=True,
                                                  return_texture=True, mtl_name="model.mtl", header="Building-as-Code")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("model.obj", text)
        for name, data in (extra or {}).items():
            z.writestr(name, data)
        z.writestr("README.txt", f"{G.project}, run {G.run_id}. Metres, {'Y' if y_up else 'Z'}-up. One object per element.\n")
    return out.getvalue()


def assimp() -> str | None:
    return shutil.which("assimp")


def _convert(src: Path, fmt: str, ext: str) -> bytes:
    exe = assimp()
    if not exe:
        raise RuntimeError("FBX and 3DS need Assimp on the server (apt install assimp-utils). GLB and OBJ work without it.")
    out = src.with_suffix(ext)
    r = subprocess.run([exe, "export", str(src), str(out), f"-f{fmt}"], capture_output=True, text=True, timeout=180)
    if not out.exists() or out.stat().st_size < 100:
        raise RuntimeError(f"Assimp could not write {fmt}: {(r.stderr or r.stdout)[-300:]}")
    return out.read_bytes()


def to_fbx(G: RunGeometry) -> bytes:
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "model.glb"
        src.write_bytes(to_glb(G))
        return _convert(src, "fbx", ".fbx")


def to_3ds(G: RunGeometry) -> bytes:
    with tempfile.TemporaryDirectory() as td:
        z = zipfile.ZipFile(io.BytesIO(to_obj_zip(G, y_up=False)))
        z.extractall(td)
        return _convert(Path(td) / "model.obj", "3ds", ".3ds")
