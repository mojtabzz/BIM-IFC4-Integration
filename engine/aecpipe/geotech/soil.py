"""Soil profile: layers, groundwater and in-situ stresses. Depth z is positive downwards from ground level."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ..codes import GAMMA_W


@dataclass
class SoilLayer:
    name: str
    thickness: float
    kind: str = "granular"          # granular | cohesive | fill | rock
    gamma: float = 18.0             # kN/m3 above water table
    gamma_sat: float = 20.0         # kN/m3 below water table
    phi: float = 30.0               # effective friction angle, degrees
    c: float = 0.0                  # effective cohesion, kPa
    cu: Optional[float] = None      # undrained shear strength, kPa (cohesive)
    E: float = 20000.0              # drained Young's modulus, kPa
    nu: float = 0.3
    Eoed: Optional[float] = None    # oedometric modulus, kPa
    Cc: Optional[float] = None      # compression index
    Cr: Optional[float] = None      # recompression index
    e0: Optional[float] = None      # initial void ratio
    ocr: float = 1.0
    cv: Optional[float] = None      # consolidation coefficient, m2/year
    Vs: Optional[float] = None      # shear wave velocity, m/s
    N60: Optional[float] = None     # SPT blow count (energy corrected)
    fines: Optional[float] = None   # fines content, %
    psi: float = 0.0                # dilatancy angle, degrees (PLAXIS)

    def eoed(self) -> float:
        if self.Eoed:
            return self.Eoed
        nu = self.nu
        return self.E * (1 - nu) / ((1 + nu) * (1 - 2 * nu))

    @property
    def consolidates(self) -> bool:
        return self.Cc is not None and self.e0 is not None


@dataclass
class SoilProfile:
    layers: list[SoilLayer]
    gwt: float = 99.0               # depth of groundwater table, m
    tops: list[float] = field(init=False)

    def __post_init__(self):
        self.tops, z = [], 0.0
        for L in self.layers:
            self.tops.append(z)
            z += L.thickness
        self.depth = z

    @classmethod
    def from_dict(cls, d: dict) -> "SoilProfile":
        layers = [SoilLayer(**{k: v for k, v in L.items() if k in SoilLayer.__dataclass_fields__})
                  for L in d["layers"]]
        return cls(layers, d.get("groundwater_depth", 99.0))

    def index_at(self, z: float) -> int:
        for i, top in enumerate(self.tops):
            if top <= z < top + self.layers[i].thickness:
                return i
        return len(self.layers) - 1

    def layer_at(self, z: float) -> SoilLayer:
        return self.layers[self.index_at(z)]

    def sigma_v(self, z: float) -> float:
        """Total vertical stress at depth z (kPa)."""
        s = 0.0
        for top, L in zip(self.tops, self.layers):
            bot = top + L.thickness
            if z <= top:
                break
            a, b = top, min(bot, z)
            dry = max(0.0, min(b, self.gwt) - a)
            wet = (b - a) - dry
            s += dry * L.gamma + wet * L.gamma_sat
        if z > self.depth:  # extend last layer
            L = self.layers[-1]
            s += (z - self.depth) * (L.gamma_sat if z > self.gwt else L.gamma)
        return s

    def u(self, z: float) -> float:
        return GAMMA_W * max(0.0, z - self.gwt)

    def sigma_v_eff(self, z: float) -> float:
        return self.sigma_v(z) - self.u(z)

    def gamma_eff_below(self, D: float, B: float) -> float:
        """Effective unit weight for the N_gamma term: interpolates between gamma and gamma' when the
        water table lies within depth B below the foundation base."""
        L = self.layer_at(D + 1e-6)
        g_sub = L.gamma_sat - GAMMA_W
        if self.gwt <= D:
            return g_sub
        if self.gwt >= D + B:
            return L.gamma
        return g_sub + (self.gwt - D) / B * (L.gamma - g_sub)

    def vs_profile(self, from_depth: float = 0.0) -> list[tuple[float, float]]:
        out = []
        for top, L in zip(self.tops, self.layers):
            bot = top + L.thickness
            if bot <= from_depth or L.Vs is None:
                continue
            out.append((bot - max(top, from_depth), L.Vs))
        return out

    def to_dict(self):
        return {"groundwater_depth": self.gwt,
                "layers": [{**L.__dict__, "top": t} for t, L in zip(self.tops, self.layers)]}
