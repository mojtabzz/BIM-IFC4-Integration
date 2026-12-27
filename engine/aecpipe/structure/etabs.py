"""ETABS back-end through the CSI API (COM). Windows only; requires a licensed ETABS v18 or later.

Builds the same BuildingModel in ETABS (materials, rectangular frame sections, frames, base restraints
or soil springs, rigid diaphragms, load patterns and loads), runs the analysis and returns joint
reactions and frame end forces per load case in the same structure as solver.run_cases().

NOT TESTED in this environment (no ETABS). Run it on the workstation with ETABS installed:
    from aecpipe.structure.etabs import EtabsAdapter
    with EtabsAdapter(attach=False) as et:
        et.build(model, springs=None)
        results = et.run(r"C:\\Projects\\riverside\\model.EDB")
"""
from __future__ import annotations

from .model import BuildingModel

UNITS_KN_M_C = 6
PATTERN_TYPE = {"G1": 1, "G2": 2, "Q": 3, "E": 5, "W": 6}   # eLoadPatternType: Dead, SuperDead, Live, Quake, Wind


class EtabsAdapter:
    def __init__(self, attach: bool = True, program_path: str | None = None):
        self.attach = attach
        self.program_path = program_path
        self.etabs = None
        self.sap = None
        self.frame_names: dict[int, str] = {}
        self.point_names: dict[int, str] = {}

    # -------------------------------------------------------------- session
    def __enter__(self):
        import comtypes.client  # noqa: WPS433 (Windows only)
        helper = comtypes.client.CreateObject("ETABSv1.Helper")
        import comtypes.gen.ETABSv1 as ETABSv1  # generated after the first CreateObject
        helper = helper.QueryInterface(ETABSv1.cHelper)
        if self.attach:
            self.etabs = helper.GetObject("CSI.ETABS.API.ETABSObject")
        else:
            self.etabs = (helper.CreateObject(self.program_path) if self.program_path
                          else helper.CreateObjectProgID("CSI.ETABS.API.ETABSObject"))
            self.etabs.ApplicationStart()
        self.sap = self.etabs.SapModel
        return self

    def __exit__(self, *exc):
        if not self.attach and self.etabs is not None:
            self.etabs.ApplicationExit(False)
        self.sap = self.etabs = None

    # -------------------------------------------------------------- model
    def build(self, m: BuildingModel, springs: dict | None = None):
        sap = self.sap
        sap.InitializeNewModel(UNITS_KN_M_C)
        sap.File.NewBlank()
        c = m.concrete
        sap.PropMaterial.SetMaterial(c.key, 2)                                   # 2 = concrete
        sap.PropMaterial.SetMPIsotropic(c.key, c.E * 1000, c.nu, c.alpha)
        sap.PropMaterial.SetWeightAndMass(c.key, 1, c.unit_weight)
        sap.PropMaterial.SetOConcrete_1(c.key, c.strengths["fck"] * 1000, False, 0, 1, 2, 0.0022, 0.0052, -0.1, 0, 0)
        for s in m.sections.values():
            sap.PropFrame.SetRectangle(s.name, c.key, s.h, s.b)                  # t3 = depth, t2 = width
            f = m.modifiers["beam" if "BEAM" in s.name else "column"]
            sap.PropFrame.SetModifiers(s.name, [1, 1, 1, 0.2, f, f, 1, 1])
        for mem in m.members.values():
            (x1, y1, z1), (x2, y2, z2) = mem.p1, mem.p2
            ret = sap.FrameObj.AddByCoord(x1, y1, z1, x2, y2, z2, "", mem.section.name, mem.label)
            self.frame_names[mem.label] = ret[0]
        # supports
        for g, nid in m.base_nodes.items():
            x, y, z = m.nodes[nid]
            name = sap.PointObj.AddCartesian(x, y, z, "", f"BASE-{g}")[0]
            self.point_names[g] = name
            if springs and g in springs:
                k = springs[g]
                sap.PointObj.SetSpring(name, [k["kx"], k["ky"], k["kz"], k["krx"], k["kry"], k["krz"]])
            else:
                sap.PointObj.SetRestraint(name, [True] * 6)
        # rigid diaphragms per level
        for lev in range(1, len(m.levels)):
            dname = f"D{lev}"
            sap.Diaphragm.SetDiaphragm(dname, False)
            for mem in m.members_of("beam"):
                if mem.storey == lev:
                    p = sap.FrameObj.GetPoints(self.frame_names[mem.label], "", "")
                    for pt in p[:2]:
                        sap.PointObj.SetDiaphragm(pt, 3, dname)
        # load patterns and loads
        for case in m.cases:
            ptype = PATTERN_TYPE.get(case.kind, 3)
            sap.LoadPatterns.Add(case.name, ptype, 1.0 if case.name == "G1" else 0.0, True)
        for case, ld in m.loads.items():
            for mem in m.members.values():
                w = [ld["udl"].get(e) for e in mem.elements]
                if any(w) and case != "G1":     # G1 self-weight via multiplier; slab G1 added below
                    sap.FrameObj.SetLoadDistributed(self.frame_names[mem.label], case, 1, 10, 0, 1,
                                                    w[0], w[0], "Global", True, True)
        # slab self weight is part of G1 loads on beams (beyond member self weight)
        gc, t = m.concrete.unit_weight, m.spec["slab_thickness"]
        for mem in m.members_of("beam"):
            w_total = m.loads["G1"]["udl"].get(mem.elements[0], 0.0)
            w_self = gc * mem.section.b * max(mem.section.h - t, 0.0)
            extra = w_total - w_self
            if extra > 0:
                sap.FrameObj.SetLoadDistributed(self.frame_names[mem.label], "G1", 1, 10, 0, 1,
                                                extra, extra, "Global", True, False)
        # lateral loads at the diaphragm centre (added as joints with loads)
        for case, levs in m.level_loads.items():
            for lev, (Fx, Fy, Mz) in levs.items():
                z = m.levels[lev][1]
                x0, x1, y0, y1 = m.plan
                pt = sap.PointObj.AddCartesian((x0 + x1) / 2, (y0 + y1) / 2, z, "", f"CM-{lev}")[0]
                sap.PointObj.SetDiaphragm(pt, 3, f"D{lev}")
                sap.PointObj.SetLoadForce(pt, case, [Fx, Fy, 0, 0, 0, Mz], True)
        sap.View.RefreshView(0, False)

    # -------------------------------------------------------------- analysis
    def run(self, path: str) -> dict:
        sap = self.sap
        sap.File.Save(path)
        sap.Analyze.RunAnalysis()
        out = {}
        for case in [c.name for c in self.sap_cases()]:
            sap.Results.Setup.DeselectAllCasesAndCombosForOutput()
            sap.Results.Setup.SetCaseSelectedForOutput(case)
            react = {}
            for g, name in self.point_names.items():
                r = sap.Results.JointReact(name, 0)
                # r: NumberResults, Obj, Elm, LoadCase, StepType, StepNum, F1, F2, F3, M1, M2, M3, ret
                react[g] = [r[6][0], r[7][0], r[8][0], r[9][0], r[10][0], r[11][0]]
            frames = {}
            for label, name in self.frame_names.items():
                r = sap.Results.FrameForce(name, 0)
                # r: N, Obj, ObjSta, Elm, ElmSta, LoadCase, StepType, StepNum, P, V2, V3, T, M2, M3, ret
                frames[label] = {"station": list(r[2]), "P": list(r[8]), "V2": list(r[9]), "V3": list(r[10]),
                                 "T": list(r[11]), "M2": list(r[12]), "M3": list(r[13])}
            out[case] = {"react": react, "frames": frames}
        return out

    def sap_cases(self):
        n, names, _ = self.sap.LoadPatterns.GetNameList()
        return [type("C", (), {"name": nm}) for nm in names]
