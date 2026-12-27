"""Quantities and schedules of a run as an Excel workbook (and the same tables as CSV files in a zip):
areas by storey and use, column, beam, slab, wall and footing schedules, concrete by grade, foundation
actions, and every check."""
from __future__ import annotations

import csv
import io
import zipfile

from shapely.geometry import Polygon

from .geometry import RunGeometry

STEEL_KG_M3 = {"column": 160, "beam": 140, "slab": 90, "footing": 60, "pedestal": 120}   # first estimate, kg/m³


def tables(G: RunGeometry) -> dict[str, tuple[list[str], list[list]]]:
    b, P = G.bundle, G.intent
    M = b["architecture"]["metrics"]
    T: dict[str, tuple[list[str], list[list]]] = {}
    T["Summary"] = (["Item", "Value"], [
        ["Project", G.project], ["Run", G.run_id], ["Code", P["project"].get("code")],
        ["Address", P["site"].get("address", "")], ["Plot (m²)", M.get("plot_m2")], ["Buildable (m²)", M.get("buildable_m2")],
        ["Footprint (m²)", M["footprint_m2"]], ["GFA (m²)", M["gfa_m2"]], ["Net (m²)", M["net_m2"]],
        ["Coverage", M.get("coverage")], ["FAR", M.get("far")], ["Storeys", M["storeys"]], ["Height (m)", M["height_m"]],
        ["Checks", b["counts"]["total"]], ["Fail", b["counts"]["fail"]], ["Review", b["counts"]["review"]],
        ["T1 X (s)", b["modal"]["T1"]["X"]], ["T1 Y (s)", b["modal"]["T1"]["Y"]],
        ["Base shear X (kN)", b["seismic"]["X"]["Fb"]], ["Base shear Y (kN)", b["seismic"]["Y"]["Fb"]],
    ])
    T["Areas"] = (["Storey", "Level (m)", "Use", "Net area (m²)", "Gross area (m²)", "Height (m)"],
                  [[e.props["name"], round(G.levels[e.storey - 1]["z"], 2), e.props["use"], e.props["net_area"],
                    round(Polygon(G.footprint).area, 2), round(e.depth, 2)] for e in G.by_kind("space")])
    des = b.get("design", {})
    T["Columns"] = (["Id", "Grid", "Storey", "Section", "b (m)", "h (m)", "Length (m)", "Volume (m³)", "Bars", "Stirrups",
                     "N max (kN)", "Result", "Max utilisation"],
                    [[e.id, e.props["grid"], e.storey, e.props["section"], e.props["b"], e.props["h"], round(e.depth, 3),
                      round(e.props["b"] * e.props["h"] * e.depth, 3), des.get("columns", {}).get(e.id, {}).get("bars"),
                      des.get("columns", {}).get(e.id, {}).get("stirrups"), des.get("columns", {}).get(e.id, {}).get("N_max"),
                      e.result, e.util] for e in G.by_kind("column")])
    T["Beams"] = (["Id", "Level", "Section", "Span (m)", "Volume (m³)", "Bottom bars", "Top bars", "Stirrups", "M+ (kNm)",
                   "M- (kNm)", "V (kN)", "Result", "Max utilisation"],
                  [[e.id, e.storey, e.props["section"], round(e.depth, 3), round(e.props["b"] * e.props["h"] * e.depth, 3),
                    *(des.get("beams", {}).get(e.id, {}).get(k) for k in ("bottom", "top", "stirrups", "M_pos", "M_neg", "V")),
                    e.result, e.util] for e in G.by_kind("beam")])
    T["Slabs"] = (["Id", "Type", "Level", "Thickness (m)", "Net area (m²)", "Volume (m³)"],
                  [[e.id, e.predefined, e.props["level"], round(e.depth, 3), round(Polygon(e.profile, e.holes).area, 2),
                    round(Polygon(e.profile, e.holes).area * e.depth, 2)] for e in G.by_kind("slab")])
    T["Walls"] = (["Id", "Kind", "Storey", "Length (m)", "Height (m)", "Thickness (m)", "Area (m²)"],
                  [[e.id, "envelope" if e.kind == "wall" else f"core {e.props['core']}", e.storey, round(e.props["length"], 2),
                    round(e.depth, 2), e.profile[2][1], round(e.props["length"] * e.depth, 2)] for e in G.by_kind("wall", "core-wall")])
    rx = b.get("reactions", {})
    T["Footings"] = (["Id", "Grid", "B (m)", "L (m)", "t (m)", "Depth (m)", "Concrete", "Volume (m³)", "G (kN)", "Q (kN)",
                      "ULS N max (kN)", "Seismic N min (kN)", "Seismic H max (kN)", "Seismic M max (kNm)", "N/area (kPa)",
                      "Settlement (mm)", "Result", "Max utilisation", "Verified by platform"],
                     [[f["id"], f["grid"], f["B"], f["L"], f["t"], f["D"], f.get("concrete"), round(f["B"] * f["L"] * f["t"], 3),
                       round(sum(rx.get(f["grid"], {}).get("characteristic", {}).get(c, {}).get("N", 0) for c in ("G1", "G2")), 1),
                       rx.get(f["grid"], {}).get("characteristic", {}).get("Q", {}).get("N"),
                       rx.get(f["grid"], {}).get("uls", {}).get("N_max"), rx.get(f["grid"], {}).get("seismic", {}).get("N_min"),
                       rx.get(f["grid"], {}).get("seismic", {}).get("H_max"), rx.get(f["grid"], {}).get("seismic", {}).get("M_max"),
                       f.get("q_design_kPa"), f.get("settlement_mm"), f.get("result"), f.get("util"),
                       "yes, against the soil profile" if f.get("verified") else "no: geotechnical engineer"]
                      for f in b["model"]["footings"]])
    conc: dict[str, dict] = {}
    for e in G.elements:
        if e.kind in STEEL_KG_M3:
            v = Polygon(e.profile, e.holes).area * e.depth
            row = conc.setdefault(e.material, {"volume": 0.0, "steel": 0.0})
            row["volume"] += v
            row["steel"] += v * STEEL_KG_M3[e.kind]
    soil = (P["site"].get("soil") or {})
    if soil:
        T["Soil"] = (["Layer", "Thickness (m)", "Kind", "γ (kN/m³)", "γsat (kN/m³)", "φ' (°)", "c' (kPa)", "cu (kPa)", "E (kPa)",
                      "Vs (m/s)", "N60"],
                     [[l.get("name"), l.get("thickness"), l.get("kind"), l.get("gamma"), l.get("gamma_sat"), l.get("phi"), l.get("c"),
                       l.get("cu"), l.get("E"), l.get("Vs"), l.get("N60")] for l in soil.get("layers", [])])
    T["Concrete"] = (["Grade", "Volume (m³)", "Reinforcement estimate (kg)", "Note"],
                     [[k, round(v["volume"], 2), round(v["steel"]), "rate per element type, for early costing"] for k, v in sorted(conc.items())])
    T["Checks"] = (["Id", "Rule", "Title", "Element", "Measured", "Required", "Result", "Utilisation", "Clause"],
                   [[c["id"], c["rule"], c["title"], c["element"], c["measured"], c["required"], c["result"], c["utilisation"],
                     c["clause"]] for c in b["checks"]])
    return T


def to_xlsx(G: RunGeometry) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    head = Font(bold=True)
    fill = {"pass": PatternFill("solid", fgColor="E7F4EC"), "review": PatternFill("solid", fgColor="FDF3E1"),
            "fail": PatternFill("solid", fgColor="FDECEA")}
    for name, (cols, rows) in tables(G).items():
        ws = wb.create_sheet(name)
        ws.append(cols)
        for c in ws[1]:
            c.font = head
            c.alignment = Alignment(wrap_text=True, vertical="top")
        for r in rows:
            ws.append(r)
        ws.freeze_panes = "A2"
        if "Result" in cols:
            k = cols.index("Result") + 1
            for row in ws.iter_rows(min_row=2):
                f = fill.get(str(row[k - 1].value))
                if f:
                    row[k - 1].fill = f
        for i, col in enumerate(cols, 1):
            width = max([len(str(col))] + [len(str(r[i - 1])) for r in rows[:200] if i - 1 < len(r)])
            ws.column_dimensions[get_column_letter(i)].width = min(max(10, width + 2), 60)
        if rows:
            ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{len(rows) + 1}"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_csv_zip(G: RunGeometry) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, (cols, rows) in tables(G).items():
            s = io.StringIO()
            w = csv.writer(s)
            w.writerow(cols)
            w.writerows(rows)
            z.writestr(f"{name.lower()}.csv", s.getvalue())
    return out.getvalue()
