"""Building frame model generated from the project input: grids, levels, columns, beams, slab panels
and characteristic load cases. Solver-independent: the OpenSees and ETABS back-ends read the same model.

Axes: X along grid_x, Y along grid_y, Z up. Base (column foot) at Z = 0 = ground level.
Column section: b along X, h along Y. Beam section: b width, h depth (vertical).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from ..codes import LoadCase
from .. import materials


@dataclass
class Section:
    name: str
    b: float
    h: float
    material: str

    @property
    def A(self):
        return self.b * self.h

    def torsion_J(self):
        a, c = max(self.b, self.h), min(self.b, self.h)
        return a * c ** 3 * (1 / 3 - 0.21 * (c / a) * (1 - c ** 4 / (12 * a ** 4)))


@dataclass
class Member:
    label: str
    kind: str                  # column | beam
    storey: int                # 1-based storey (columns) / level index (beams)
    section: Section
    p1: tuple
    p2: tuple
    nodes: list = field(default_factory=list)
    elements: list = field(default_factory=list)
    grid: str = ""
    perimeter: bool = False

    @property
    def length(self):
        return math.dist(self.p1, self.p2)


@dataclass
class Panel:
    label: str
    level: int
    x0: float
    x1: float
    y0: float
    y1: float


class BuildingModel:
    def __init__(self):
        self.nodes: dict[int, tuple] = {}
        self.elements: dict[int, dict] = {}
        self.members: dict[str, Member] = {}
        self.panels: list[Panel] = []
        self.levels: list[tuple[str, float]] = []      # (name, z) including base
        self.level_nodes: dict[int, list[int]] = {}    # level index (>=1) -> nodes
        self.base_nodes: dict[str, int] = {}           # grid label -> node
        self.sections: dict[str, Section] = {}
        self.cases: list[LoadCase] = []
        self.loads: dict[str, dict] = {}               # case -> {"udl": {eid: w}, "nodal": {nid: [6]}}
        self.level_loads: dict[str, dict] = {}         # case -> {level: (Fx, Fy, Mz)} at diaphragm master
        self.concrete = None
        self.rebar = None
        self.modifiers = {"beam": 0.5, "column": 0.5}
        self.spec: dict = {}
        self._nid = 0
        self._eid = 0
        self._coord_index: dict[tuple, int] = {}

    # --------------------------------------------------------------- helpers
    def node(self, x, y, z):
        key = (round(x, 4), round(y, 4), round(z, 4))
        if key in self._coord_index:
            return self._coord_index[key]
        self._nid += 1
        self.nodes[self._nid] = key
        self._coord_index[key] = self._nid
        return self._nid

    def element(self, i, j, member: Member):
        self._eid += 1
        self.elements[self._eid] = {"i": i, "j": j, "member": member.label, "kind": member.kind}
        member.elements.append(self._eid)
        return self._eid

    def add_udl(self, case, member: Member, w):
        d = self.loads.setdefault(case, {"udl": {}, "nodal": {}})["udl"]
        for e in member.elements:
            d[e] = d.get(e, 0.0) + w

    def add_nodal(self, case, nid, vec):
        d = self.loads.setdefault(case, {"udl": {}, "nodal": {}})["nodal"]
        old = d.get(nid, [0.0] * 6)
        d[nid] = [a + b for a, b in zip(old, vec)]

    def members_of(self, kind):
        return [m for m in self.members.values() if m.kind == kind]

    @property
    def plan(self):
        gx, gy = self.spec["grid_x"], self.spec["grid_y"]
        return (min(gx), max(gx), min(gy), max(gy))

    def level_weight(self, case_factors: dict) -> list[float]:
        """Vertical load (kN) lumped at each level (index 1..n) for the given case factors."""
        nlev = len(self.levels) - 1
        W = [0.0] * (nlev + 1)
        for case, f in case_factors.items():
            ld = self.loads.get(case)
            if not ld or not f:
                continue
            for e, w in ld["udl"].items():
                el = self.elements[e]
                m = self.members[el["member"]]
                Lseg = math.dist(self.nodes[el["i"]], self.nodes[el["j"]])
                if m.kind == "beam":
                    W[m.storey] += f * w * Lseg
                else:   # column weight: half to level below, half to level above
                    W[m.storey] += f * w * Lseg * 0.5
                    if m.storey - 1 >= 1:
                        W[m.storey - 1] += f * w * Lseg * 0.5
            for nid, vec in ld["nodal"].items():
                z = self.nodes[nid][2]
                lev = min(range(1, nlev + 1), key=lambda k: abs(self.levels[k][1] - z))
                W[lev] += -f * vec[2]
        return W


def _col_section(spec, storey, conc):
    for c in spec["columns"]:
        a, b = c["storeys"]
        if a <= storey <= b:
            return Section(f"RC-COL {int(c['b']*1000)}x{int(c['h']*1000)} {conc}", c["b"], c["h"], conc)
    raise ValueError(f"No column section for storey {storey}")


def generate(spec: dict) -> BuildingModel:
    m = BuildingModel()
    m.spec = spec
    conc = spec.get("concrete", "C30/37")
    m.concrete = materials.get(conc)
    m.rebar = materials.get(spec.get("rebar", "B450C"))
    m.modifiers.update(spec.get("stiffness_modifiers", {}))
    gx, gy = spec["grid_x"], spec["grid_y"]
    nx = spec.get("grid_names_x") or [str(i + 1) for i in range(len(gx))]
    ny = spec.get("grid_names_y") or [chr(65 + i) for i in range(len(gy))]
    heights = spec["storey_heights"]
    nseg = int(spec.get("beam_segments", 4))
    z = 0.0
    m.levels = [("Base", 0.0)]
    for k, h in enumerate(heights, 1):
        z += h
        m.levels.append(("Roof" if k == len(heights) else f"Level {k}", round(z, 3)))
    bsec = Section(f"RC-BEAM {int(spec['beams']['b']*1000)}x{int(spec['beams']['h']*1000)} {conc}",
                   spec["beams"]["b"], spec["beams"]["h"], conc)
    m.sections[bsec.name] = bsec

    # Active bays: by default the full grid. A footprint that is not a rectangle (L, U, T shapes) passes
    # the bays it covers; columns stand at their corners, beams run along their edges, and an edge with a
    # bay on one side only is on the perimeter (facade load).
    nbx, nby = len(gx) - 1, len(gy) - 1
    bays = {tuple(b) for b in spec.get("bays") or [(ix, iy) for ix in range(nbx) for iy in range(nby)]}
    if not bays or any(not (0 <= ix < nbx and 0 <= iy < nby) for ix, iy in bays):
        raise ValueError("bays must be (ix, iy) pairs inside the grid")
    active = {(ix + dx, iy + dy) for ix, iy in bays for dx in (0, 1) for dy in (0, 1)}
    edge_x: dict[tuple, int] = {}      # (ix, iy): span ix→ix+1 along grid line iy
    edge_y: dict[tuple, int] = {}      # (ix, iy): span iy→iy+1 along grid line ix
    for ix, iy in bays:
        for k in ((ix, iy), (ix, iy + 1)):
            edge_x[k] = edge_x.get(k, 0) + 1
        for k in ((ix, iy), (ix + 1, iy)):
            edge_y[k] = edge_y.get(k, 0) + 1

    # columns
    for s in range(1, len(heights) + 1):
        z0, z1 = m.levels[s - 1][1], m.levels[s][1]
        sec = _col_section(spec, s, conc)
        m.sections[sec.name] = sec
        for ix, x in enumerate(gx):
            for iy, y in enumerate(gy):
                if (ix, iy) not in active:
                    continue
                g = f"{ny[iy]}{nx[ix]}"
                around = sum((ix - dx, iy - dy) in bays for dx in (0, 1) for dy in (0, 1))
                mem = Member(f"C-{g}-S{s}", "column", s, sec, (x, y, z0), (x, y, z1), grid=g, perimeter=around < 4)
                i, j = m.node(x, y, z0), m.node(x, y, z1)
                mem.nodes = [i, j]
                m.element(i, j, mem)
                m.members[mem.label] = mem
                if s == 1:
                    m.base_nodes[g] = i

    # beams (subdivided) and panels
    for lev in range(1, len(heights) + 1):
        zl = m.levels[lev][1]
        lvl_nodes = set()
        def beam(p1, p2, label, perim):
            mem = Member(label, "beam", lev, bsec, p1, p2, perimeter=perim)
            prev = m.node(*p1)
            mem.nodes = [prev]
            for k in range(1, nseg + 1):
                t = k / nseg
                nid = m.node(p1[0] + t * (p2[0] - p1[0]), p1[1] + t * (p2[1] - p1[1]), zl)
                m.element(prev, nid, mem)
                mem.nodes.append(nid)
                prev = nid
            lvl_nodes.update(mem.nodes)
            m.members[label] = mem
        for iy, y in enumerate(gy):
            for ix in range(nbx):
                if (ix, iy) in edge_x:
                    beam((gx[ix], y, zl), (gx[ix + 1], y, zl), f"B-L{lev}-{ny[iy]}-{nx[ix]}{nx[ix+1]}",
                         edge_x[(ix, iy)] == 1)
        for ix, x in enumerate(gx):
            for iy in range(nby):
                if (ix, iy) in edge_y:
                    beam((x, gy[iy], zl), (x, gy[iy + 1], zl), f"B-L{lev}-{nx[ix]}-{ny[iy]}{ny[iy+1]}",
                         edge_y[(ix, iy)] == 1)
        m.level_nodes[lev] = sorted(lvl_nodes)
        for ix in range(nbx):
            for iy in range(nby):
                if (ix, iy) in bays:
                    m.panels.append(Panel(f"P-L{lev}-{ny[iy]}{nx[ix]}", lev, gx[ix], gx[ix + 1], gy[iy], gy[iy + 1]))
    _assign_loads(m, spec, nx, ny)
    return m


def _beam_on_edge(m, lev, a, b, fixed, along):
    """Find the beam at level lev along an axis between a and b at fixed coordinate."""
    for mem in m.members_of("beam"):
        if mem.storey != lev:
            continue
        (x1, y1, _), (x2, y2, _) = mem.p1, mem.p2
        if along == "x" and abs(y1 - fixed) < 1e-6 and abs(y2 - fixed) < 1e-6 and \
                abs(min(x1, x2) - a) < 1e-6 and abs(max(x1, x2) - b) < 1e-6:
            return mem
        if along == "y" and abs(x1 - fixed) < 1e-6 and abs(x2 - fixed) < 1e-6 and \
                abs(min(y1, y2) - a) < 1e-6 and abs(max(y1, y2) - b) < 1e-6:
            return mem
    raise KeyError("beam not found")


def _assign_loads(m: BuildingModel, spec: dict, nx, ny):
    L = spec["loads"]
    use = spec.get("use", "A")
    nlev = len(m.levels) - 1
    gc = m.concrete.unit_weight
    t_slab = spec["slab_thickness"]
    m.cases = [LoadCase("G1", "G1"), LoadCase("G2", "G2"), LoadCase("Q", "Q", use),
               LoadCase("Qroof", "Q", "H"), LoadCase("S", "Q", "snow")]
    # self weight of frame members (beam weight below slab only, to avoid double counting)
    for mem in m.members.values():
        if mem.kind == "column":
            m.add_udl("G1", mem, gc * mem.section.A)
        else:
            m.add_udl("G1", mem, gc * mem.section.b * max(mem.section.h - t_slab, 0.0))
    # slab loads to beams by two-way tributary areas (45° yield lines)
    for p in m.panels:
        lx, ly = p.x1 - p.x0, p.y1 - p.y0
        s, l = min(lx, ly), max(lx, ly)
        tri, trap = s * s / 4, s * l / 2 - s * s / 4
        roof = p.level == nlev
        loads = {"G1": gc * t_slab, "G2": L["G2_roof"] if roof else L["G2_floor"]}
        if roof:
            loads.update({"Qroof": L.get("Q_roof", 0.5), "S": L.get("snow", 0.0)})
        else:
            loads["Q"] = L["Q_floor"]
        edges = [("x", p.x0, p.x1, p.y0, lx), ("x", p.x0, p.x1, p.y1, lx),
                 ("y", p.y0, p.y1, p.x0, ly), ("y", p.y0, p.y1, p.x1, ly)]
        for along, a, b, fixed, length in edges:
            beam = _beam_on_edge(m, p.level, a, b, fixed, along)
            area = tri if abs(length - s) < 1e-9 and lx != ly else (trap if lx != ly else tri)
            for case, q in loads.items():
                if q:
                    m.add_udl(case, beam, q * area / length)
    # facade on perimeter beams (all levels below roof) and parapet at roof
    for mem in m.members_of("beam"):
        if mem.perimeter:
            w = L.get("facade_line", 0.0) if mem.storey < nlev else L.get("parapet_line", 0.0)
            if w:
                m.add_udl("G2", mem, w)
