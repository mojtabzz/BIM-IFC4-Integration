# -*- coding: utf-8 -*-
"""Build the structural Revit model from an aecpipe Revit spec (schema aecpipe.revit/1.0).

Run inside Revit 2023 or later:
  * pyRevit (IronPython 2.7 or CPython engine): save as a pushbutton script or run from the pyRevit
    "Run script" command;
  * Dynamo: paste into a Python Script node (CPython3) — the document is taken from DocumentManager;
  * RevitPythonShell.

What it creates: materials (identity + structural asset), levels, grids, column / beam / footing
family types (duplicated from the metric library families named in config), floor types, columns,
beams, floors and isolated footings, with Mark and Comments filled from the design.
Re-running updates existing levels / types by name and skips elements whose Mark already exists.

The script is defensive: every element is wrapped so one failure does not stop the build; a summary
of everything that could not be done is printed at the end. Written for Python 2.7 and 3 (no f-strings).
"""
import json

import clr
clr.AddReference("RevitAPI")
from Autodesk.Revit.DB import (BuiltInParameter, Color, CompoundStructure, CurveLoop, ElementId,  # noqa: E402
                               ElementTransformUtils, FamilySymbol, FilteredElementCollector, Floor,
                               FloorType, Grid, Level, Line, Material, MaterialAspect,
                               MaterialFunctionAssignment, PropertySetElement, StorageType, Transaction,
                               UnitTypeId, UnitUtils, XYZ)
from Autodesk.Revit.DB.Structure import (StructuralAsset, StructuralAssetClass, StructuralBehavior,  # noqa: E402
                                         StructuralType)
from System.Collections.Generic import List  # noqa: E402

try:
    doc = __revit__.ActiveUIDocument.Document  # noqa: F821  (pyRevit / RPS)
except NameError:
    clr.AddReference("RevitServices")
    from RevitServices.Persistence import DocumentManager
    doc = DocumentManager.Instance.CurrentDBDocument

SPEC = json.loads(r'''__SPEC_JSON__''')
CFG = SPEC["config"]
LOG = []
DONE = {}


def log(msg):
    LOG.append(msg)


def count(key):
    DONE[key] = DONE.get(key, 0) + 1


def m(v):
    return UnitUtils.ConvertToInternalUnits(float(v), UnitTypeId.Meters)


def mpa(v):
    return UnitUtils.ConvertToInternalUnits(float(v), UnitTypeId.Megapascals)


def kgm3(v):
    return UnitUtils.ConvertToInternalUnits(float(v), UnitTypeId.KilogramsPerCubicMeter)


def per_c(v):
    return UnitUtils.ConvertToInternalUnits(float(v), UnitTypeId.InverseDegreesCelsius)


def type_name(e):
    p = e.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
    return p.AsString() if p else None


def element_name(e):
    try:
        return e.Name
    except Exception:
        return type_name(e)


def by_name(cls, name):
    for e in FilteredElementCollector(doc).OfClass(cls):
        if element_name(e) == name:
            return e
    return None


def existing_marks():
    marks = set()
    for e in FilteredElementCollector(doc).WhereElementIsNotElementType():
        p = e.get_Parameter(BuiltInParameter.ALL_MODEL_MARK)
        if p and p.AsString():
            marks.add(p.AsString())
    return marks


def set_text(el, bip, value):
    p = el.get_Parameter(bip)
    if p and not p.IsReadOnly:
        p.Set(value)


def set_material(el, mat):
    for pn in ("Structural Material", "Material"):
        p = el.LookupParameter(pn)
        if p and not p.IsReadOnly and p.StorageType == StorageType.ElementId:
            p.Set(mat.Id)
            return True
    p = el.get_Parameter(BuiltInParameter.STRUCTURAL_MATERIAL_PARAM)
    if p and not p.IsReadOnly:
        p.Set(mat.Id)
        return True
    return False


# ------------------------------------------------------------------ materials
ASSET_CLASS = {"Concrete": StructuralAssetClass.Concrete, "Metal": StructuralAssetClass.Metal,
               "Wood": StructuralAssetClass.Wood, "Basic": StructuralAssetClass.Basic}


def ensure_material(md):
    mat = by_name(Material, md["name"])
    if mat is None:
        mat = doc.GetElement(Material.Create(doc, md["name"]))
        count("materials created")
    mat.MaterialClass = md["material_class"]
    r, g, b = md["color_rgb"]
    mat.Color = Color(r, g, b)
    set_text(mat, BuiltInParameter.ALL_MODEL_DESCRIPTION, md["description"])
    try:
        asset = StructuralAsset(md["name"] + " - structural", ASSET_CLASS.get(md["structural_asset_class"],
                                                                             StructuralAssetClass.Basic))
        asset.Behavior = StructuralBehavior.Isotropic
        asset.Density = kgm3(md["density"])
        asset.SetYoungModulus(mpa(md["E"]))
        asset.SetPoissonRatio(float(md["nu"]))
        asset.SetShearModulus(mpa(md["G"]))
        asset.SetThermalExpansionCoefficient(per_c(md["alpha"]))
        if "concrete_compression_MPa" in md:
            asset.ConcreteCompression = mpa(md["concrete_compression_MPa"])
        if "min_yield_MPa" in md:
            asset.MinimumYieldStress = mpa(md["min_yield_MPa"])
        if "min_tensile_MPa" in md:
            asset.MinimumTensileStrength = mpa(md["min_tensile_MPa"])
        pse = PropertySetElement.Create(doc, asset)
        mat.SetMaterialAspectByPropertySet(MaterialAspect.Structural, pse.Id)
    except Exception as ex:
        log("Structural asset for '{0}' not set ({1}) — set it in Material Browser".format(md["name"], ex))
    return mat


# ------------------------------------------------------------------ datums
def ensure_level(name, elev):
    lv = by_name(Level, name)
    if lv is None:
        lv = Level.Create(doc, m(elev))
        lv.Name = name
        count("levels created")
    else:
        lv.Elevation = m(elev)
    return lv


def ensure_grid(gd):
    if by_name(Grid, gd["name"]) is not None:
        return
    line = Line.CreateBound(XYZ(m(gd["start"][0]), m(gd["start"][1]), 0), XYZ(m(gd["end"][0]), m(gd["end"][1]), 0))
    g = Grid.Create(doc, line)
    g.Name = gd["name"]
    count("grids created")


# ------------------------------------------------------------------ types
def find_symbol(family_key):
    fam = CFG[family_key]
    for s in FilteredElementCollector(doc).OfClass(FamilySymbol):
        if s.Family.Name == fam:
            return s
    path = CFG.get("family_paths", {}).get(family_key)
    if path:
        if doc.LoadFamily(path):
            return find_symbol(family_key)
    raise Exception("Family '{0}' is not loaded — load it or change config.{1}".format(fam, family_key))


def ensure_family_type(family_key, tname, dims, param_map, mat):
    base = find_symbol(family_key)
    for s in FilteredElementCollector(doc).OfClass(FamilySymbol):
        if s.Family.Name == base.Family.Name and type_name(s) == tname:
            t = s
            break
    else:
        t = base.Duplicate(tname)
        count("family types created")
    for key, pname in param_map.items():
        p = t.LookupParameter(pname)
        if p and not p.IsReadOnly:
            p.Set(m(dims[key]))
        else:
            log("Type '{0}': parameter '{1}' not found / read-only".format(tname, pname))
    if not set_material(t, mat):
        pass   # instance parameter in many library families: set on placement
    if not t.IsActive:
        t.Activate()
    return t


def ensure_floor_type(fd, mat):
    for ft in FilteredElementCollector(doc).OfClass(FloorType):
        if type_name(ft) == fd["name"]:
            return ft
    base = None
    for ft in FilteredElementCollector(doc).OfClass(FloorType):
        if not ft.IsFoundationSlab:
            base = ft
            break
    ft = base.Duplicate(fd["name"])
    cs = CompoundStructure.CreateSingleLayerCompoundStructure(MaterialFunctionAssignment.Structure,
                                                              m(fd["thickness"]), mat.Id)
    ft.SetCompoundStructure(cs)
    count("floor types created")
    return ft


# ------------------------------------------------------------------ build
def run():
    t = Transaction(doc, "aecpipe: build structural model")
    t.Start()
    try:
        mats = {}
        for md in SPEC["materials"]:
            try:
                mats[md["name"]] = ensure_material(md)
            except Exception as ex:
                log("Material '{0}': {1}".format(md["name"], ex))
        levels = {}
        for ld in SPEC["levels"]:
            levels[ld["name"]] = ensure_level(ld["name"], ld["elevation"])
        for gd in SPEC["grids"]:
            try:
                ensure_grid(gd)
            except Exception as ex:
                log("Grid '{0}': {1}".format(gd["name"], ex))
        doc.Regenerate()

        ft = SPEC["family_types"]
        types = {}
        for kind, key, pmap in (("columns", "column_family", "column_params"),
                                ("beams", "beam_family", "beam_params"),
                                ("footings", "footing_family", "footing_params")):
            for td in ft[kind]:
                try:
                    types[td["name"]] = ensure_family_type(key, td["name"], td, CFG[pmap], mats[td["material"]])
                except Exception as ex:
                    log("Type '{0}': {1}".format(td["name"], ex))
        for fd in ft["floors"]:
            try:
                types[fd["name"]] = ensure_floor_type(fd, mats[fd["material"]])
            except Exception as ex:
                log("Floor type '{0}': {1}".format(fd["name"], ex))
        doc.Regenerate()

        marks = existing_marks()
        el = SPEC["elements"]
        for c in el["columns"]:
            if c["mark"] in marks or c["type"] not in types:
                continue
            try:
                base, top = levels[c["base_level"]], levels[c["top_level"]]
                inst = doc.Create.NewFamilyInstance(XYZ(m(c["x"]), m(c["y"]), base.Elevation), types[c["type"]],
                                                    base, StructuralType.Column)
                inst.get_Parameter(BuiltInParameter.FAMILY_TOP_LEVEL_PARAM).Set(top.Id)
                inst.get_Parameter(BuiltInParameter.FAMILY_BASE_LEVEL_OFFSET_PARAM).Set(m(c.get("base_offset", 0.0)))
                inst.get_Parameter(BuiltInParameter.FAMILY_TOP_LEVEL_OFFSET_PARAM).Set(0.0)
                set_material(inst, mats[c["material"]])
                set_text(inst, BuiltInParameter.ALL_MODEL_MARK, c["mark"])
                set_text(inst, BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS, c["comments"])
                count("columns")
            except Exception as ex:
                log("Column {0}: {1}".format(c["mark"], ex))
        for b in el["beams"]:
            if b["mark"] in marks or b["type"] not in types:
                continue
            try:
                lv = levels[b["level"]]
                line = Line.CreateBound(XYZ(m(b["start"][0]), m(b["start"][1]), lv.Elevation),
                                        XYZ(m(b["end"][0]), m(b["end"][1]), lv.Elevation))
                inst = doc.Create.NewFamilyInstance(line, types[b["type"]], lv, StructuralType.Beam)
                set_material(inst, mats[b["material"]])
                set_text(inst, BuiltInParameter.ALL_MODEL_MARK, b["mark"])
                set_text(inst, BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS, b["comments"])
                count("beams")
            except Exception as ex:
                log("Beam {0}: {1}".format(b["mark"], ex))
        for f in el["floors"]:
            if f["mark"] in marks or f["type"] not in types:
                continue
            try:
                lv = levels[f["level"]]
                pts = [XYZ(m(x), m(y), lv.Elevation) for x, y in f["boundary"]]
                loop = CurveLoop()
                for i in range(len(pts)):
                    loop.Append(Line.CreateBound(pts[i], pts[(i + 1) % len(pts)]))
                loops = List[CurveLoop]()
                loops.Add(loop)
                fl = Floor.Create(doc, loops, types[f["type"]].Id, lv.Id, True, None, 0.0)
                set_text(fl, BuiltInParameter.ALL_MODEL_MARK, f["mark"])
                count("floors")
            except Exception as ex:
                log("Floor {0}: {1}".format(f["mark"], ex))
        for f in el["footings"]:
            if f["mark"] in marks or f["type"] not in types:
                continue
            try:
                lv = levels[f["level"]]
                inst = doc.Create.NewFamilyInstance(XYZ(m(f["x"]), m(f["y"]), lv.Elevation), types[f["type"]],
                                                    lv, StructuralType.Footing)
                if abs(f.get("top_offset", 0.0)) > 1e-6:
                    ElementTransformUtils.MoveElement(doc, inst.Id, XYZ(0, 0, m(f["top_offset"])))
                set_material(inst, mats[f["material"]])
                set_text(inst, BuiltInParameter.ALL_MODEL_MARK, f["mark"])
                set_text(inst, BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS, f["comments"])
                count("footings")
            except Exception as ex:
                log("Footing {0}: {1}".format(f["mark"], ex))
        t.Commit()
    except Exception as ex:
        t.RollBack()
        log("Build rolled back: {0}".format(ex))

    print("aecpipe Revit build — {0}".format(SPEC["project"]["name"]))
    for k in sorted(DONE):
        print("  {0}: {1}".format(k, DONE[k]))
    print("Expected: {0}".format(SPEC["expected_counts"]))
    if LOG:
        print("\nItems needing attention ({0}):".format(len(LOG)))
        for line in LOG:
            print("  - " + line)


run()
