"""Material library with design values and the Revit material definition for each grade.

Every material the pipeline uses is resolved here, so the structural model, the design checks,
PLAXIS and Revit all read the same numbers.

Sources: EN 1992-1-1 Table 3.1 (concrete), NTC 2018 §11.3.2 (B450C), EN 1993-1-1 Table 3.1
(structural steel, t <= 40 mm), EN 338:2016 (solid timber), EN 14080:2013 (glulam).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

CONCRETE_FCK = {"C20/25": 20, "C25/30": 25, "C28/35": 28, "C30/37": 30, "C32/40": 32, "C35/45": 35,
                "C40/50": 40, "C45/55": 45, "C50/60": 50}
REBAR = {"B450C": (450, 540, "NTC 2018 §11.3.2.1"), "B500B": (500, 540, "EN 1992-1-1 Annex C"),
         "B500C": (500, 575, "EN 1992-1-1 Annex C")}
STEEL = {"S235": (235, 360), "S275": (275, 430), "S355": (355, 490), "S460": (460, 540)}
# fm,k  ft,0,k  fc,0,k  fv,k  E0,mean(MPa)  rho_k  rho_mean (kg/m3)
TIMBER = {
    "C24": (24, 14.5, 21, 4.0, 11000, 350, 420, "EN 338:2016"),
    "GL24h": (24, 19.2, 24, 3.5, 11500, 385, 420, "EN 14080:2013"),
    "GL28h": (28, 22.3, 28, 3.5, 12600, 425, 460, "EN 14080:2013"),
    "GL32h": (32, 25.6, 32, 3.5, 14200, 440, 490, "EN 14080:2013"),
}


@dataclass
class Material:
    key: str
    family: str                 # concrete | rebar | steel | timber | masonry | soil | finish
    grade: str
    standard: str
    density: float              # kg/m3 (for Revit) — unit weight in kN/m3 is density*9.81/1000
    E: float                    # MPa (mean / design modulus for analysis)
    nu: float
    alpha: float                # 1/°C
    strengths: dict = field(default_factory=dict)   # MPa
    design: dict = field(default_factory=dict)      # design values with partial factors
    revit: dict = field(default_factory=dict)

    @property
    def G(self):
        return self.E / (2 * (1 + self.nu))

    @property
    def unit_weight(self):  # kN/m3
        return self.density * 9.81 / 1000.0

    def to_dict(self):
        d = asdict(self)
        d["G"] = round(self.G, 1)
        d["unit_weight_kN_m3"] = round(self.unit_weight, 2)
        return d


def _revit(name, mclass, asset_class, color, description, extra=None):
    d = {"name": name, "material_class": mclass, "structural_asset_class": asset_class,
         "color_rgb": color, "description": description}
    d.update(extra or {})
    return d


def concrete(grade: str, gamma_c=1.5, alpha_cc=0.85, reinforced=True) -> Material:
    """EN 1992-1-1 Table 3.1. alpha_cc = 0.85 (NTC 2018 §4.1.2.1.1.1 / Italian NA); EC2 recommends 1.0."""
    fck = CONCRETE_FCK[grade]
    fcm = fck + 8
    fctm = 0.30 * fck ** (2 / 3) if fck <= 50 else 2.12 * __import__("math").log(1 + fcm / 10)
    Ecm = 22000 * (fcm / 10) ** 0.3
    dens = 2500 if reinforced else 2400
    return Material(
        key=grade, family="concrete", grade=grade, standard="EN 1992-1-1 Table 3.1 / EN 206",
        density=dens, E=round(Ecm), nu=0.2, alpha=1.0e-5,
        strengths={"fck": fck, "fck_cube": int(grade.split("/")[1]), "fcm": fcm,
                   "fctm": round(fctm, 2), "fctk005": round(0.7 * fctm, 2)},
        design={"gamma_c": gamma_c, "alpha_cc": alpha_cc, "fcd": round(alpha_cc * fck / gamma_c, 2),
                "fctd": round(0.7 * fctm / gamma_c, 2), "eps_cu3": 0.0035, "eps_c3": 0.00175},
        revit=_revit(f"Concrete {grade}", "Concrete", "Concrete", (192, 192, 192),
                     f"Cast-in-place reinforced concrete {grade}, Ecm={Ecm/1000:.1f} GPa",
                     {"concrete_compression_MPa": fck, "lightweight": False}),
    )


def rebar(grade: str, gamma_s=1.15) -> Material:
    fyk, ftk, std = REBAR[grade]
    return Material(
        key=grade, family="rebar", grade=grade, standard=std, density=7850, E=200000, nu=0.3,
        alpha=1.2e-5, strengths={"fyk": fyk, "ftk": ftk},
        design={"gamma_s": gamma_s, "fyd": round(fyk / gamma_s, 1), "eps_ud": 0.0675},
        revit=_revit(f"Rebar {grade}", "Metal", "Metal", (120, 70, 50),
                     f"Reinforcing steel {grade}, fyk={fyk} MPa",
                     {"min_yield_MPa": fyk, "min_tensile_MPa": ftk}),
    )


def steel(grade: str, gM0=1.0, gM1=1.0, gM2=1.25) -> Material:
    fy, fu = STEEL[grade]
    return Material(
        key=grade, family="steel", grade=grade, standard="EN 1993-1-1 Table 3.1 / EN 10025-2",
        density=7850, E=210000, nu=0.3, alpha=1.2e-5, strengths={"fy": fy, "fu": fu},
        design={"gM0": gM0, "gM1": gM1, "gM2": gM2, "fyd": fy / gM0},
        revit=_revit(f"Steel {grade}", "Metal", "Metal", (90, 110, 140),
                     f"Structural steel {grade}, fy={fy} MPa (t<=40 mm)",
                     {"min_yield_MPa": fy, "min_tensile_MPa": fu}),
    )


def timber(grade: str, gamma_M=None) -> Material:
    fm, ft0, fc0, fv, E0, rk, rm, std = TIMBER[grade]
    gM = gamma_M or (1.25 if grade.startswith("GL") else 1.30)
    return Material(
        key=grade, family="timber", grade=grade, standard=std, density=rm, E=E0, nu=0.35,
        alpha=5e-6, strengths={"fm_k": fm, "ft0_k": ft0, "fc0_k": fc0, "fv_k": fv, "rho_k": rk},
        design={"gamma_M": gM, "kmod_medium_SC1": 0.8},
        revit=_revit(f"Timber {grade}", "Wood", "Wood", (196, 154, 108),
                     f"{'Glued laminated' if grade.startswith('GL') else 'Solid softwood'} timber {grade}",
                     {"bending_MPa": fm, "compression_parallel_MPa": fc0, "shear_MPa": fv}),
    )


def masonry(name="Masonry hollow clay fb=10", fk=4.0, density=1400) -> Material:
    return Material(key=name, family="masonry", grade=name, standard="EN 1996-1-1", density=density,
                    E=1000 * fk, nu=0.25, alpha=6e-6, strengths={"fk": fk},
                    revit=_revit(name, "Masonry", "Basic", (178, 102, 76), "Infill masonry (non-structural)"))


def soil_material(layer) -> Material:
    """Revit/PLAXIS material for a soil layer (site context, not structural)."""
    return Material(key=f"Soil {layer.name}", family="soil", grade=layer.name, standard="Site investigation",
                    density=round(layer.gamma / 9.81 * 1000), E=layer.E / 1000.0, nu=layer.nu, alpha=0.0,
                    strengths={"phi_deg": layer.phi, "c_kPa": layer.c, "cu_kPa": layer.cu},
                    revit=_revit(f"Soil - {layer.name}", "Earth", "Basic", (150, 120, 80),
                                 f"{layer.kind} soil, phi'={layer.phi}°, c'={layer.c} kPa"))


def get(spec: str) -> Material:
    """Resolve a grade string: 'C30/37', 'B450C', 'S355', 'GL24h'..."""
    s = spec.strip()
    if s in CONCRETE_FCK:
        return concrete(s)
    if s in REBAR:
        return rebar(s)
    if s in STEEL:
        return steel(s)
    if s in TIMBER:
        return timber(s)
    raise KeyError(f"Unknown material grade '{spec}'")


class MaterialRegistry:
    """Collects every material used by the project, with where it is used."""

    def __init__(self):
        self.items: dict[str, Material] = {}
        self.usage: dict[str, set] = {}

    def use(self, mat: Material, where: str) -> Material:
        self.items.setdefault(mat.key, mat)
        self.usage.setdefault(mat.key, set()).add(where)
        return self.items[mat.key]

    def to_list(self):
        out = []
        for k, m in self.items.items():
            d = m.to_dict()
            d["used_in"] = sorted(self.usage.get(k, []))
            out.append(d)
        return out
