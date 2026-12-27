"""IFC 4.3 export of a run: architecture and structure in one georeferenced model.

- Site with the plot boundary, georeferenced: IfcMapConversion to the UTM zone of the site (EPSG 326xx),
  true north, and the site latitude / longitude.
- Building in its own frame (grid axes along X and Y, as Revit and most BIM tools expect).
- Storeys at the slab levels; floor slabs following the footprint with core openings; envelope walls;
  core walls; one IfcSpace per storey with its net area; columns, beams, pedestals and pad footings.
- Standard Pset_*Common and Qto_* sets, and BaC_Verification on every structural element: run id,
  bundle hash, worst result, highest verified utilisation, governing check, signer.

GlobalIds are deterministic per run and element, so BCF topics and the Revit add-in point at the same
objects.
"""
from __future__ import annotations

import math
from pathlib import Path

import ifcopenshell
import ifcopenshell.api.aggregate
import ifcopenshell.api.context
import ifcopenshell.api.georeference
import ifcopenshell.api.geometry
import ifcopenshell.api.material
import ifcopenshell.api.pset
import ifcopenshell.api.root
import ifcopenshell.api.spatial
import ifcopenshell.api.unit
import ifcopenshell.guid

from .. import __version__
from .geometry import Elem, RunGeometry, build_geometry, guid_uuid, map_conversion

_RANK = {"pass": 0, "review": 1, "fail": 2}


def ifc_guid(run_id: str, element_id: str) -> str:
    return ifcopenshell.guid.compress(guid_uuid(run_id, element_id).hex)


def _status(checks: list[dict]) -> dict[str, dict]:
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


def _dms(v: float) -> tuple[int, int, int, int]:
    s = -1 if v < 0 else 1
    v = abs(v)
    d = int(v)
    m = int((v - d) * 60)
    sec = (v - d - m / 60) * 3600
    return (s * d, s * m, s * int(sec), s * int(round((sec - int(sec)) * 1e6)))


class _Writer:
    def __init__(self, G: RunGeometry, record: dict, signature: dict | None):
        self.G, self.rec, self.sig = G, record, signature
        self.f = ifcopenshell.file(schema="IFC4X3")
        self.status = _status(G.bundle["checks"])
        self.materials: dict[str, object] = {}

    # ---------------------------------------------------------------- helpers
    def entity(self, ifc_class, eid, name, predefined=None):
        e = ifcopenshell.api.root.create_entity(self.f, ifc_class=ifc_class, predefined_type=predefined, name=name)
        e.GlobalId = ifc_guid(self.G.run_id, eid)
        return e

    def material(self, name):
        if name not in self.materials:
            cat = "concrete" if name.startswith("C") and "/" in name else "masonry"
            self.materials[name] = ifcopenshell.api.material.add_material(self.f, name=f"Concrete {name}" if cat == "concrete" else name,
                                                                         category=cat)
        return self.materials[name]

    def psets(self, product, sets: dict):
        for name, props in sets.items():
            if not props:
                continue
            if name.startswith("Qto_"):
                q = ifcopenshell.api.pset.add_qto(self.f, product=product, name=name)
                ifcopenshell.api.pset.edit_qto(self.f, qto=q, properties={k: float(v) for k, v in props.items() if v is not None})
            else:
                ps = ifcopenshell.api.pset.add_pset(self.f, product=product, name=name)
                ifcopenshell.api.pset.edit_pset(self.f, pset=ps, properties={k: v for k, v in props.items() if v is not None})

    def curve(self, pts):
        f = self.f
        pts = [(float(x), float(y)) for x, y in pts]
        return f.create_entity("IfcPolyline", Points=[f.create_entity("IfcCartesianPoint", Coordinates=p) for p in pts + pts[:1]])

    def profile(self, e: Elem):
        f = self.f
        if e.kind in ("column", "beam", "pedestal", "footing"):
            (x0, y0), (x1, y1) = e.profile[0], e.profile[2]
            return f.create_entity("IfcRectangleProfileDef", ProfileType="AREA",
                                   ProfileName=e.props.get("section") or f"{x1 - x0:.2f}x{y1 - y0:.2f}",
                                   XDim=float(x1 - x0), YDim=float(y1 - y0))
        if e.holes:
            return f.create_entity("IfcArbitraryProfileDefWithVoids", ProfileType="AREA", OuterCurve=self.curve(e.profile),
                                   InnerCurves=[self.curve(h) for h in e.holes])
        return f.create_entity("IfcArbitraryClosedProfileDef", ProfileType="AREA", OuterCurve=self.curve(e.profile))

    def verification(self, eid):
        s = self.status.get(eid, {"result": "pass", "util": None, "governing": "", "n": 0})
        return {"RunId": self.rec.get("id", ""), "BundleHash": self.rec.get("bundle_hash", ""),
                "IntentHash": self.rec.get("intent_hash", ""), "Result": s["result"],
                "MaxUtilisation": None if s["util"] is None else round(float(s["util"]), 4),
                "GoverningCheck": s["governing"] or None, "ChecksCount": int(s["n"]),
                "SignedBy": self.sig["engineer"] if self.sig else None}

    # ---------------------------------------------------------------- model
    def write(self) -> ifcopenshell.file:
        f, G = self.f, self.G
        P = G.intent
        self.project = ifcopenshell.api.root.create_entity(f, ifc_class="IfcProject", name=G.project)
        self.project.GlobalId = ifc_guid(G.run_id, "project")
        ifcopenshell.api.unit.assign_unit(f, units=[ifcopenshell.api.unit.add_si_unit(f, unit_type=t)
                                                    for t in ("LENGTHUNIT", "AREAUNIT", "VOLUMEUNIT")])
        model = ifcopenshell.api.context.add_context(f, context_type="Model")
        self.body = ifcopenshell.api.context.add_context(f, context_type="Model", context_identifier="Body",
                                                         target_view="MODEL_VIEW", parent=model)
        self.plan = ifcopenshell.api.context.add_context(f, context_type="Model", context_identifier="FootPrint",
                                                         target_view="PLAN_VIEW", parent=model)
        geo = map_conversion(G.origin, G.frame)
        ifcopenshell.api.georeference.add_georeferencing(f, ifc_class="IfcMapConversion", name=f"EPSG:{geo['epsg']}")
        zone = geo["epsg"] % 100
        ifcopenshell.api.georeference.edit_georeferencing(
            f, projected_crs={"Name": f"EPSG:{geo['epsg']}", "Description": f"WGS 84 / UTM zone {zone}{'N' if geo['lat'] >= 0 else 'S'}",
                              "GeodeticDatum": "WGS84", "MapProjection": "UTM", "MapZone": f"{zone}{'N' if geo['lat'] >= 0 else 'S'}"},
            coordinate_operation={"Eastings": geo["eastings"], "Northings": geo["northings"], "OrthogonalHeight": 0.0,
                                  "XAxisAbscissa": geo["x_axis"][0], "XAxisOrdinate": geo["x_axis"][1], "Scale": 1.0})
        ifcopenshell.api.georeference.edit_true_north(f, true_north=geo["true_north"])

        self.site = self.entity("IfcSite", "site", "Site")
        self.site.RefLatitude, self.site.RefLongitude = _dms(geo["lat"]), _dms(geo["lon"])
        self.site.RefElevation = 0.0
        addr = P["site"].get("address")
        if addr:
            self.site.Description = addr
        self.building = self.entity("IfcBuilding", "building", G.project)
        ifcopenshell.api.aggregate.assign_object(f, products=[self.site], relating_object=self.project)
        ifcopenshell.api.aggregate.assign_object(f, products=[self.building], relating_object=self.site)
        for o in (self.site, self.building):
            ifcopenshell.api.geometry.edit_object_placement(f, product=o)
        if G.plot:
            curves = [self.curve(G.plot)] + ([self.curve(G.buildable)] if G.buildable else [])
            rep = f.create_entity("IfcShapeRepresentation", ContextOfItems=self.plan, RepresentationIdentifier="FootPrint",
                                  RepresentationType="GeometricCurveSet", Items=[f.create_entity("IfcGeometricCurveSet", Elements=curves)])
            self.site.Representation = f.create_entity("IfcProductDefinitionShape", Representations=[rep])
        M = G.bundle["architecture"]["metrics"]
        self.psets(self.site, {"Pset_SiteCommon": {"TotalArea": M.get("plot_m2"), "BuildableArea": M.get("buildable_m2"),
                                                   "BuildingHeightLimit": (P["site"].get("rules") or {}).get("max_height")},
                               "BaC_Site": {"Source": P["site"].get("source", {}).get("kind"),
                                            "SourceRef": P["site"].get("source", {}).get("ref") or None,
                                            "GroundCategory": P["site"].get("ground_category"),
                                            "Topography": P["site"].get("topography"),
                                            "ag_g": P["site"]["seismic"]["ag_g"]}})
        self.psets(self.building, {"Pset_BuildingCommon": {"NumberOfStoreys": len(G.levels) - 1, "GrossPlannedArea": M["gfa_m2"],
                                                           "NetPlannedArea": M["net_m2"]},
                                   "BaC_Run": self._run_props()})

        self.storeys = []
        for i, lv in enumerate(G.levels):
            st = self.entity("IfcBuildingStorey", f"storey-{i}", lv["name"])
            st.Elevation = float(lv["z"])
            ifcopenshell.api.aggregate.assign_object(f, products=[st], relating_object=self.building)
            m = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, lv["z"]], [0, 0, 0, 1]]
            ifcopenshell.api.geometry.edit_object_placement(f, product=st, matrix=m)
            self.storeys.append(st)
        self.grid()
        for e in G.elements:
            self.element(e)
        return f

    def _run_props(self):
        r, P = self.rec, self.G.intent
        props = {"RunId": r.get("id", ""), "ParentRunId": r.get("parent") or "", "Message": r.get("message", ""),
                 "Author": r.get("author", ""), "Created": r.get("created", ""), "IntentHash": r.get("intent_hash", ""),
                 "BundleHash": r.get("bundle_hash", ""), "Code": P["project"].get("code", "NTC2018"),
                 "Exporter": f"Building-as-Code {__version__}"}
        if self.sig:
            props.update({"SignedBy": self.sig["engineer"], "Registration": self.sig["registration"],
                          "SignedAt": self.sig["signed_at"], "Seal": self.sig["seal"]})
        return props

    def element(self, e: Elem):
        f = self.f
        storey = self.storeys[min(max(e.storey - (1 if e.kind in ("column", "wall", "space") else 0), 0), len(self.storeys) - 1)]
        if e.kind == "beam":
            storey = self.storeys[min(e.storey, len(self.storeys) - 1)]
        el = self.entity(e.ifc_class, e.id, e.props.get("name") if e.kind == "space" else e.id, e.predefined)
        if e.kind == "pedestal":
            el.ObjectType = "PEDESTAL"
        if e.kind == "space":
            ifcopenshell.api.aggregate.assign_object(f, products=[el], relating_object=storey)
            el.LongName = f"{e.props['name']} ({e.props['use']})"
        else:
            el.Tag = e.id
            ifcopenshell.api.spatial.assign_container(f, products=[el], relating_structure=storey)
        ifcopenshell.api.geometry.edit_object_placement(f, product=el, matrix=e.matrix.tolist())
        rep = ifcopenshell.api.geometry.add_profile_representation(f, context=self.body, profile=self.profile(e), depth=float(e.depth))
        ifcopenshell.api.geometry.assign_representation(f, product=el, representation=rep)
        if e.material:
            ifcopenshell.api.material.assign_material(f, products=[el], type="IfcMaterial", material=self.material(e.material))
        self.psets(el, self.sets(e))

    def sets(self, e: Elem) -> dict:
        P = self.G.intent
        St = P["structure"]
        des = self.G.bundle.get("design", {})
        if e.kind in ("column", "beam"):
            d = (des.get("columns" if e.kind == "column" else "beams") or {}).get(e.id, {})
            reinf = {k: str(v) for k, v in d.items() if k in ("bars", "bottom", "top", "stirrups", "stirrups_critical_zone")}
            A_ = e.props["b"] * e.props["h"]
            q = {"Length": e.depth, "CrossSectionArea": A_, "GrossVolume": A_ * e.depth}
            common = {"Reference": e.props["section"], "LoadBearing": True}
            out = {"Pset_ConcreteElementGeneral": {"StrengthClass": e.material, "ReinforcementStrengthClass": St.get("rebar", "B450C")},
                   "BaC_Reinforcement": reinf or None, "BaC_Verification": self.verification(e.id)}
            if e.kind == "column":
                out.update({"Pset_ColumnCommon": common, "Qto_ColumnBaseQuantities": q})
            else:
                out.update({"Pset_BeamCommon": {**common, "Span": e.depth}, "Qto_BeamBaseQuantities": q})
            return out
        if e.kind == "pedestal":
            A_ = e.props["b"] * e.props["h"]
            return {"Pset_ColumnCommon": {"Reference": "Pedestal", "LoadBearing": True},
                    "Qto_ColumnBaseQuantities": {"Length": e.depth, "CrossSectionArea": A_, "GrossVolume": A_ * e.depth}}
        if e.kind == "footing":
            ft = e.props
            return {"Pset_FootingCommon": {"Reference": f"{ft['B']:.2f} x {ft['L']:.2f} x {ft['t']:.2f} m", "LoadBearing": True},
                    "Pset_ConcreteElementGeneral": {"StrengthClass": e.material},
                    "Qto_FootingBaseQuantities": {"Length": ft["L"], "Width": ft["B"], "Height": ft["t"],
                                                  "GrossVolume": ft["B"] * ft["L"] * ft["t"]},
                    "BaC_Foundation": {"FoundingDepth": ft["D"], "DesignAxialLoadKN": ft.get("N_design"),
                                       "DesignPressureKPa": ft.get("q_design_kPa"),
                                       "CharacteristicPressureKPa": ft.get("q_char"), "SettlementMm": ft.get("settlement_mm"),
                                       "VerifiedByPlatform": bool(ft.get("verified")),
                                       "Note": "Sized by the user; bearing, sliding and settlement verified against the soil profile"
                                       if ft.get("verified") else "Sized by the user; no soil profile: verify with the geotechnical engineer"},
                    "BaC_Verification": self.verification(e.id)}
        if e.kind == "slab":
            from shapely.geometry import Polygon
            poly = Polygon(e.profile, e.holes)
            return {"Pset_SlabCommon": {"LoadBearing": True, "IsExternal": e.predefined in ("ROOF", "BASESLAB")},
                    "Pset_ConcreteElementGeneral": {"StrengthClass": e.material},
                    "Qto_SlabBaseQuantities": {"Depth": e.depth, "NetArea": poly.area, "Perimeter": poly.exterior.length,
                                               "NetVolume": poly.area * e.depth}}
        if e.kind in ("wall", "core-wall"):
            L = e.props["length"]
            t = e.profile[2][1]
            return {"Pset_WallCommon": {"IsExternal": e.kind == "wall", "LoadBearing": False,
                                        "Reference": "Envelope" if e.kind == "wall" else f"Core {e.props['core']} ({e.props['kind']})"},
                    "Qto_WallBaseQuantities": {"Length": L, "Height": e.depth, "Width": t, "GrossVolume": L * t * e.depth}}
        if e.kind == "space":
            return {"Pset_SpaceCommon": {"Reference": e.props["use"], "IsExternal": False},
                    "Qto_SpaceBaseQuantities": {"NetFloorArea": e.props["net_area"], "Height": e.depth,
                                                "NetVolume": e.props["net_area"] * e.depth}}
        return {}

    def grid(self):
        f, g = self.f, self.G.grid
        x0, x1, y0, y1 = min(g["x"]), max(g["x"]), min(g["y"]), max(g["y"])
        ext = 2.0

        def axis(tag, p, q):
            c = f.create_entity("IfcPolyline", Points=[f.create_entity("IfcCartesianPoint", Coordinates=(float(p[0]), float(p[1]))),
                                                       f.create_entity("IfcCartesianPoint", Coordinates=(float(q[0]), float(q[1])))])
            return f.create_entity("IfcGridAxis", AxisTag=tag, AxisCurve=c, SameSense=True), c

        u = [axis(n, (x, y0 - ext), (x, y1 + ext)) for n, x in zip(g["names_x"], g["x"])]
        v = [axis(n, (x0 - ext, y), (x1 + ext, y)) for n, y in zip(g["names_y"], g["y"])]
        grid = self.entity("IfcGrid", "grid", "Structural grid")
        grid.UAxes, grid.VAxes = [a for a, _ in u], [a for a, _ in v]
        ifcopenshell.api.spatial.assign_container(f, products=[grid], relating_structure=self.storeys[0])
        ifcopenshell.api.geometry.edit_object_placement(f, product=grid)
        rep = f.create_entity("IfcShapeRepresentation", ContextOfItems=self.plan, RepresentationIdentifier="FootPrint",
                              RepresentationType="GeometricCurveSet",
                              Items=[f.create_entity("IfcGeometricCurveSet", Elements=[c for _, c in u + v])])
        grid.Representation = f.create_entity("IfcProductDefinitionShape", Representations=[rep])


def export(bundle: dict, record: dict | None = None, signature: dict | None = None) -> ifcopenshell.file:
    G = build_geometry(bundle, record)
    return _Writer(G, record or {}, signature).write()


def write(bundle: dict, path: str | Path, record: dict | None = None, signature: dict | None = None) -> Path:
    path = Path(path)
    export(bundle, record, signature).write(str(path))
    return path
