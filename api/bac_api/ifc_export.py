"""Export a run bundle to IFC 4.3 with IfcOpenShell.

Every element carries the run's provenance in a `BaC_Verification` property set: run id, bundle
and intent hashes, worst result, highest verified utilisation, governing check and, if the run is
signed, who signed and when. A model opened in Revit, Archicad, BIMcollab or any IFC viewer can then
be traced back to the exact checks that verified it.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import ifcopenshell
import ifcopenshell.api.aggregate
import ifcopenshell.api.context
import ifcopenshell.api.geometry
import ifcopenshell.api.material
import ifcopenshell.api.pset
import ifcopenshell.api.root
import ifcopenshell.api.spatial
import ifcopenshell.api.unit

from . import __version__

_RANK = {"pass": 0, "review": 1, "fail": 2}


def _status(checks: list[dict]) -> dict[str, dict]:
    """Per element: worst result, highest verified (pass/fail) utilisation, governing check, count."""
    out: dict[str, dict] = {}
    for c in checks:
        e = out.setdefault(c["element"], {"result": "pass", "util": None, "governing": "", "n": 0})
        e["n"] += 1
        if _RANK[c["result"]] > _RANK[e["result"]]:
            e["result"] = c["result"]
        u = c["utilisation"]
        if c["result"] != "review" and u is not None and math.isfinite(u) and (e["util"] is None or u > e["util"]):
            e["util"], e["governing"] = u, f"{c['rule']}: {c['title']}"
    return out


def _matrix(origin, x_axis, z_axis) -> np.ndarray:
    z = np.asarray(z_axis, float)
    z /= np.linalg.norm(z)
    x = np.asarray(x_axis, float)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    m = np.eye(4)
    m[:3, 0], m[:3, 1], m[:3, 2], m[:3, 3] = x, y, z, origin
    return m


class _Writer:
    def __init__(self, bundle: dict, record: dict | None, signature: dict | None, schema: str):
        self.b, self.record, self.sig = bundle, record or {}, signature
        self.f = ifcopenshell.file(schema=schema)
        self.status = _status(bundle["checks"])
        self.profiles: dict[tuple, Any] = {}
        self.materials: dict[str, Any] = {}

    # ---------------------------------------------------------------- set-up
    def setup(self):
        f, P = self.f, self.b["intent"]
        self.project = ifcopenshell.api.root.create_entity(f, ifc_class="IfcProject", name=P["project"]["name"])
        units = [ifcopenshell.api.unit.add_si_unit(f, unit_type=t) for t in ("LENGTHUNIT", "AREAUNIT", "VOLUMEUNIT")]
        ifcopenshell.api.unit.assign_unit(f, units=units)
        model = ifcopenshell.api.context.add_context(f, context_type="Model")
        self.body = ifcopenshell.api.context.add_context(f, context_type="Model", context_identifier="Body",
                                                         target_view="MODEL_VIEW", parent=model)
        self.footprint = ifcopenshell.api.context.add_context(f, context_type="Model", context_identifier="FootPrint",
                                                              target_view="PLAN_VIEW", parent=model)
        self.site = ifcopenshell.api.root.create_entity(f, ifc_class="IfcSite", name="Site")
        self.building = ifcopenshell.api.root.create_entity(f, ifc_class="IfcBuilding", name=P["project"]["name"])
        ifcopenshell.api.aggregate.assign_object(f, products=[self.site], relating_object=self.project)
        ifcopenshell.api.aggregate.assign_object(f, products=[self.building], relating_object=self.site)
        for obj in (self.site, self.building):
            ifcopenshell.api.geometry.edit_object_placement(f, product=obj)
        self.storeys = []
        for lv in self.b["model"]["levels"]:
            st = ifcopenshell.api.root.create_entity(f, ifc_class="IfcBuildingStorey", name=lv["name"])
            st.Elevation = float(lv["z"])
            ifcopenshell.api.aggregate.assign_object(f, products=[st], relating_object=self.building)
            ifcopenshell.api.geometry.edit_object_placement(f, product=st, matrix=_matrix((0, 0, lv["z"]), (1, 0, 0), (0, 0, 1)))
            self.storeys.append(st)
        self._psets(self.project, {"BaC_Run": self._run_props()})

    def _run_props(self) -> dict:
        r, P = self.record, self.b["intent"]
        props = {"RunId": r.get("id", ""), "ParentRunId": r.get("parent") or "", "Message": r.get("message", ""),
                 "Author": r.get("author", ""), "Created": r.get("created", ""), "IntentHash": r.get("intent_hash", ""),
                 "BundleHash": r.get("bundle_hash", ""), "Code": P["project"]["code"],
                 "GroundCategory": P["site"].get("ground_category", "C"), "Exporter": f"Building-as-Code {__version__}"}
        if self.sig:
            props.update({"SignedBy": self.sig["engineer"], "Registration": self.sig["registration"],
                          "SignedAt": self.sig["signed_at"], "Seal": self.sig["seal"]})
        return props

    # ---------------------------------------------------------------- helpers
    def _profile(self, name: str, xdim: float, ydim: float):
        key = (round(xdim, 4), round(ydim, 4))
        if key not in self.profiles:
            self.profiles[key] = self.f.create_entity("IfcRectangleProfileDef", ProfileType="AREA", ProfileName=name,
                                                      XDim=float(xdim), YDim=float(ydim))
        return self.profiles[key]

    def _material(self, grade: str):
        if grade not in self.materials:
            self.materials[grade] = ifcopenshell.api.material.add_material(self.f, name=f"Concrete {grade}", category="concrete")
        return self.materials[grade]

    def _psets(self, product, sets: dict[str, dict]):
        for name, props in sets.items():
            ps = ifcopenshell.api.pset.add_pset(self.f, product=product, name=name)
            ifcopenshell.api.pset.edit_pset(self.f, pset=ps, properties={k: v for k, v in props.items() if v is not None})

    def _qto(self, product, name: str, props: dict):
        q = ifcopenshell.api.pset.add_qto(self.f, product=product, name=name)
        ifcopenshell.api.pset.edit_qto(self.f, qto=q, properties=props)

    def _verification(self, element_id: str) -> dict:
        s = self.status.get(element_id, {"result": "pass", "util": None, "governing": "", "n": 0})
        return {"RunId": self.record.get("id", ""), "BundleHash": self.record.get("bundle_hash", ""),
                "IntentHash": self.record.get("intent_hash", ""), "Result": s["result"],
                "MaxUtilisation": None if s["util"] is None else round(float(s["util"]), 4),
                "GoverningCheck": s["governing"] or None, "ChecksCount": int(s["n"]),
                "SignedBy": self.sig["engineer"] if self.sig else None}

    def _element(self, ifc_class: str, predefined: str | None, name: str, profile, depth: float, matrix, storey,
                 grade: str, sets: dict, qto: tuple[str, dict]):
        f = self.f
        el = ifcopenshell.api.root.create_entity(f, ifc_class=ifc_class, predefined_type=predefined, name=name)
        el.Tag = name
        ifcopenshell.api.spatial.assign_container(f, products=[el], relating_structure=storey)
        ifcopenshell.api.geometry.edit_object_placement(f, product=el, matrix=matrix)
        rep = ifcopenshell.api.geometry.add_profile_representation(f, context=self.body, profile=profile, depth=float(depth))
        ifcopenshell.api.geometry.assign_representation(f, product=el, representation=rep)
        ifcopenshell.api.material.assign_material(f, products=[el], type="IfcMaterial", material=self._material(grade))
        self._psets(el, sets)
        self._qto(el, *qto)
        return el

    # ---------------------------------------------------------------- elements
    def members(self):
        P = self.b["intent"]
        grade, rebar = P["structure"].get("concrete", "C30/37"), P["structure"].get("rebar", "B450C")
        design = self.b.get("design", {})
        for m in self.b["model"]["members"]:
            a, c = np.array(m["p1"], float), np.array(m["p2"], float)
            L = float(np.linalg.norm(c - a))
            prof = self._profile(m["section"], m["b"], m["h"])
            common = {"Reference": m["section"], "LoadBearing": True}
            concrete = {"StrengthClass": grade, "ReinforcementStrengthClass": rebar}
            d = (design.get("columns" if m["kind"] == "column" else "beams") or {}).get(m["id"], {})
            reinf = {k: str(v) for k, v in d.items() if k in ("bars", "bottom", "top", "stirrups", "stirrups_critical_zone")}
            qto_props = {"Length": L, "CrossSectionArea": m["b"] * m["h"], "GrossVolume": m["b"] * m["h"] * L}
            if m["kind"] == "column":
                self._element("IfcColumn", "COLUMN", m["id"], prof, L, _matrix(a, (1, 0, 0), (0, 0, 1)),
                              self.storeys[m["storey"] - 1], grade,
                              {"Pset_ColumnCommon": common, "Pset_ConcreteElementGeneral": concrete,
                               "BaC_Reinforcement": reinf or None, "BaC_Verification": self._verification(m["id"])},
                              ("Qto_ColumnBaseQuantities", qto_props))
            else:
                axis = c - a
                axis[2] = 0.0
                x_axis = np.cross((0, 0, 1), axis)
                origin = a - np.array((0, 0, m["h"] / 2))
                self._element("IfcBeam", "BEAM", m["id"], prof, L, _matrix(origin, x_axis, axis),
                              self.storeys[min(m["storey"], len(self.storeys) - 1)], grade,
                              {"Pset_BeamCommon": {**common, "Span": L}, "Pset_ConcreteElementGeneral": concrete,
                               "BaC_Reinforcement": reinf or None, "BaC_Verification": self._verification(m["id"])},
                              ("Qto_BeamBaseQuantities", qto_props))

    def slabs(self):
        grade = self.b["intent"]["structure"].get("concrete", "C30/37")
        for s in self.b["model"]["slabs"]:
            w, l = s["x1"] - s["x0"], s["y1"] - s["y0"]
            prof = self._profile(f"Slab {w:.2f}x{l:.2f}", w, l)
            origin = ((s["x0"] + s["x1"]) / 2, (s["y0"] + s["y1"]) / 2, s["z"] - s["t"])
            self._element("IfcSlab", "FLOOR", s["id"], prof, s["t"], _matrix(origin, (1, 0, 0), (0, 0, 1)),
                          self.storeys[min(s["level"], len(self.storeys) - 1)], grade,
                          {"Pset_SlabCommon": {"LoadBearing": True}, "Pset_ConcreteElementGeneral": {"StrengthClass": grade},
                           "BaC_Verification": self._verification(s["id"])},
                          ("Qto_SlabBaseQuantities", {"Width": w, "Length": l, "Depth": s["t"], "GrossVolume": w * l * s["t"]}))

    def footings(self):
        P = self.b["intent"]
        grade = (P["structure"].get("footings") or {}).get("concrete", "C25/30")
        for ft in self.b["model"]["footings"]:
            prof = self._profile(f"Pad {ft['B']:.2f}x{ft['L']:.2f}", ft["B"], ft["L"])
            self._element("IfcFooting", "PAD_FOOTING", ft["id"], prof, ft["t"],
                          _matrix((ft["x"], ft["y"], -ft["D"]), (1, 0, 0), (0, 0, 1)), self.storeys[0], grade,
                          {"Pset_FootingCommon": {"Reference": f"{ft['B']:.2f} x {ft['L']:.2f} x {ft['t']:.2f} m", "LoadBearing": True},
                           "Pset_ConcreteElementGeneral": {"StrengthClass": grade},
                           "BaC_Foundation": {"FoundingDepth": ft["D"], "DesignAxialLoadKN": ft.get("N_design"),
                                              "DesignPressureKPa": ft.get("q_design_kPa"),
                                              "VerifiedByPlatform": False,
                                              "Note": "Sized by the user; verify with the geotechnical engineer"},
                           "BaC_Verification": self._verification(ft["id"])},
                          ("Qto_FootingBaseQuantities", {"Length": ft["L"], "Width": ft["B"], "Height": ft["t"],
                                                          "GrossVolume": ft["B"] * ft["L"] * ft["t"]}))

    def grid(self):
        f, g = self.f, self.b["model"]["grid"]
        x0, x1, y0, y1 = min(g["x"]), max(g["x"]), min(g["y"]), max(g["y"])
        ext = 2.0

        def axis(tag, p, q):
            curve = f.create_entity("IfcPolyline", Points=[f.create_entity("IfcCartesianPoint", Coordinates=(float(p[0]), float(p[1]))),
                                                           f.create_entity("IfcCartesianPoint", Coordinates=(float(q[0]), float(q[1])))])
            return f.create_entity("IfcGridAxis", AxisTag=tag, AxisCurve=curve, SameSense=True), curve

        u = [axis(n, (x, y0 - ext), (x, y1 + ext)) for n, x in zip(g["names_x"], g["x"])]
        v = [axis(n, (x0 - ext, y), (x1 + ext, y)) for n, y in zip(g["names_y"], g["y"])]
        grid = ifcopenshell.api.root.create_entity(f, ifc_class="IfcGrid", name="Structural grid")
        grid.UAxes, grid.VAxes = [a for a, _ in u], [a for a, _ in v]
        ifcopenshell.api.spatial.assign_container(f, products=[grid], relating_structure=self.storeys[0])
        ifcopenshell.api.geometry.edit_object_placement(f, product=grid)
        items = f.create_entity("IfcGeometricCurveSet", Elements=[c for _, c in u + v])
        rep = f.create_entity("IfcShapeRepresentation", ContextOfItems=self.footprint, RepresentationIdentifier="FootPrint",
                              RepresentationType="GeometricCurveSet", Items=[items])
        grid.Representation = f.create_entity("IfcProductDefinitionShape", Representations=[rep])


def export(bundle: dict, record: dict | None = None, signature: dict | None = None,
           schema: str = "IFC4X3") -> ifcopenshell.file:
    w = _Writer(bundle, record, signature, schema)
    w.setup()
    w.grid()
    w.footings()
    w.members()
    w.slabs()
    return w.f


def write(bundle: dict, path: str | Path, record: dict | None = None, signature: dict | None = None) -> Path:
    path = Path(path)
    export(bundle, record, signature).write(str(path))
    return path
