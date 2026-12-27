// Building-as-Code for Revit: build a run as native Revit elements, and export its plans to DWG.
//
//   Import run   reads model.bac-revit.json and creates levels, grids, structural columns and beams
//                (one type per section), floors with core openings, walls, isolated footings and rooms,
//                and sets the survey point from the run's georeferencing. Each element gets the run's
//                element id in Mark and its check result in Comments. Save the document as .rvt.
//   Export DWG   exports every floor and structural plan view of the document to DWG (AutoCAD 2018).
//
// Families: the metric library's M_Concrete-Rectangular-Column, M_Concrete-Rectangular Beam and
// M_Footing-Rectangular are used if they are loaded; otherwise the add-in loads them from Revit's
// library folder, or tells you which one is missing.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Structure;
using Autodesk.Revit.UI;

namespace BuildingAsCode.Revit
{
    internal static class U
    {
        public const double Ft = 0.3048;
        public static double F(double metres) => metres / Ft;
        public static XYZ P(double x, double y, double z = 0) => new XYZ(F(x), F(y), F(z));
    }

    [Transaction(TransactionMode.Manual)]
    public sealed class ImportRun : IExternalCommand
    {
        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
        {
            var doc = data.Application.ActiveUIDocument?.Document;
            if (doc == null || doc.IsFamilyDocument) { message = "Open a project document first."; return Result.Failed; }
            var dlg = new FileOpenDialog("Building-as-Code run (*.json)|*.json") { Title = "Import a Building-as-Code run" };
            if (dlg.Show() != ItemSelectionDialogResult.Confirmed) return Result.Cancelled;
            var path = ModelPathUtils.ConvertModelPathToUserVisiblePath(dlg.GetSelectedModelPath());
            BacModel model;
            try { model = JsonSerializer.Deserialize<BacModel>(File.ReadAllText(path)) ?? throw new InvalidDataException("empty file"); }
            catch (Exception ex) { message = $"Could not read {Path.GetFileName(path)}: {ex.Message}"; return Result.Failed; }
            if (model.Schema != "bac.revit/1") { message = $"Expected schema bac.revit/1, found '{model.Schema}'."; return Result.Failed; }

            var report = new Builder(doc, model).Build();
            TaskDialog.Show("Building-as-Code", report);
            return Result.Succeeded;
        }
    }

    internal sealed class Builder
    {
        private readonly Document _doc;
        private readonly BacModel _m;
        private readonly Dictionary<string, Level> _levels = new Dictionary<string, Level>();
        private readonly List<string> _log = new List<string>();
        private int _made;

        public Builder(Document doc, BacModel model) { _doc = doc; _m = model; }

        public string Build()
        {
            using (var tg = new TransactionGroup(_doc, "Building-as-Code import"))
            {
                tg.Start();
                Step("Levels and grids", LevelsAndGrids);
                Step("Survey point", Georeference);
                Step("Columns", Columns);
                Step("Beams", Beams);
                Step("Floors", Floors);
                Step("Walls", Walls);
                Step("Footings", Footings);
                Step("Rooms", Rooms);
                tg.Assimilate();
            }
            return $"Run {_m.Project.RunId} of {_m.Project.Name}: {_made} elements created.\n\n" + string.Join("\n", _log) +
                   "\n\nFootings are sized by the user; see Comments for their verification.";
        }

        private void Step(string name, Action<Transaction> body)
        {
            using (var t = new Transaction(_doc, $"BaC: {name}"))
            {
                t.Start();
                var before = _made;
                try { body(t); t.Commit(); _log.Add($"{name}: {_made - before}"); }
                catch (Exception ex) { t.RollBack(); _log.Add($"{name}: skipped ({ex.Message})"); }
            }
        }

        private void Tag(Element e, string id, string result = "", double? util = null)
        {
            e.get_Parameter(BuiltInParameter.ALL_MODEL_MARK)?.Set(id);
            var note = $"BaC run {_m.Project.RunId}" + (string.IsNullOrEmpty(result) ? "" : $": {result}") +
                       (util.HasValue ? $", utilisation {util.Value:0.00}" : "");
            e.get_Parameter(BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)?.Set(note);
            _made++;
        }

        // ------------------------------------------------------------------ levels, grids, survey point
        private void LevelsAndGrids(Transaction t)
        {
            var existing = new FilteredElementCollector(_doc).OfClass(typeof(Level)).Cast<Level>().ToList();
            foreach (var l in _m.Levels)
            {
                var lv = existing.FirstOrDefault(x => x.Name == l.Name) ??
                         existing.FirstOrDefault(x => Math.Abs(x.Elevation - U.F(l.Elevation)) < 1e-4);
                if (lv == null) { lv = Level.Create(_doc, U.F(l.Elevation)); _made++; }
                else lv.Elevation = U.F(l.Elevation);
                try { lv.Name = l.Name; } catch { /* name used by another level */ }
                _levels[l.Name] = lv;
            }
            var names = new HashSet<string>(new FilteredElementCollector(_doc).OfClass(typeof(Grid)).Cast<Grid>().Select(g => g.Name));
            foreach (var g in _m.Grids)
            {
                if (names.Contains(g.Name)) continue;
                var grid = Grid.Create(_doc, Line.CreateBound(U.P(g.Start[0], g.Start[1]), U.P(g.End[0], g.End[1])));
                grid.Name = g.Name;
                _made++;
            }
        }

        private void Georeference(Transaction t)
        {
            var g = _m.Georeference;
            if (g.Epsg == 0) return;
            var pos = new ProjectPosition(U.F(g.Eastings), U.F(g.Northings), 0, g.AngleToTrueNorthDeg * Math.PI / 180.0);
            _doc.ActiveProjectLocation.SetProjectPosition(XYZ.Zero, pos);
            _doc.SiteLocation.Latitude = g.Latitude * Math.PI / 180.0;
            _doc.SiteLocation.Longitude = g.Longitude * Math.PI / 180.0;
            _log.Add($"Survey point: EPSG:{g.Epsg} E {g.Eastings:0.000} N {g.Northings:0.000}");
        }

        // ------------------------------------------------------------------ families and types
        private FamilySymbol Symbol(BuiltInCategory cat, string familyName, string libraryFile)
        {
            var sym = new FilteredElementCollector(_doc).OfClass(typeof(FamilySymbol)).OfCategory(cat).Cast<FamilySymbol>()
                .FirstOrDefault(s => s.FamilyName.Equals(familyName, StringComparison.OrdinalIgnoreCase));
            if (sym != null) return sym;
            var lib = _doc.Application.GetLibraryPaths().Values.Select(p => Directory.Exists(p)
                ? Directory.GetFiles(p, libraryFile, SearchOption.AllDirectories).FirstOrDefault() : null).FirstOrDefault(f => f != null);
            if (lib == null || !_doc.LoadFamily(lib, out var fam))
                throw new InvalidOperationException($"load the family '{familyName}' ({libraryFile}) and run the import again");
            return (FamilySymbol)_doc.GetElement(fam.GetFamilySymbolIds().First());
        }

        private FamilySymbol Sized(FamilySymbol baseSym, string name, IDictionary<string, double> sizes)
        {
            var family = baseSym.Family;
            foreach (var id in family.GetFamilySymbolIds())
                if (_doc.GetElement(id) is FamilySymbol s && s.Name == name) return s;
            var dup = (FamilySymbol)baseSym.Duplicate(name);
            foreach (var kv in sizes) dup.LookupParameter(kv.Key)?.Set(U.F(kv.Value));
            return dup;
        }

        private Level L(string name) => _levels.TryGetValue(name, out var l) ? l : throw new KeyException(name);

        private sealed class KeyException : Exception { public KeyException(string n) : base($"level '{n}' not found") { } }

        // ------------------------------------------------------------------ elements
        private void Columns(Transaction t)
        {
            if (_m.Columns.Count == 0) return;
            var baseSym = Symbol(BuiltInCategory.OST_StructuralColumns, "M_Concrete-Rectangular-Column", "M_Concrete-Rectangular-Column.rfa");
            foreach (var c in _m.Columns)
            {
                var sym = Sized(baseSym, c.Type, new Dictionary<string, double> { ["b"] = c.B, ["h"] = c.H });
                if (!sym.IsActive) sym.Activate();
                var inst = _doc.Create.NewFamilyInstance(U.P(c.X, c.Y), sym, L(c.BaseLevel), StructuralType.Column);
                inst.get_Parameter(BuiltInParameter.FAMILY_TOP_LEVEL_PARAM)?.Set(L(c.TopLevel).Id);
                inst.get_Parameter(BuiltInParameter.FAMILY_BASE_LEVEL_OFFSET_PARAM)?.Set(0.0);
                inst.get_Parameter(BuiltInParameter.FAMILY_TOP_LEVEL_OFFSET_PARAM)?.Set(0.0);
                Tag(inst, c.Id, c.Result, c.Utilisation);
            }
        }

        private void Beams(Transaction t)
        {
            if (_m.Beams.Count == 0) return;
            var baseSym = Symbol(BuiltInCategory.OST_StructuralFraming, "M_Concrete-Rectangular Beam", "M_Concrete-Rectangular Beam.rfa");
            foreach (var b in _m.Beams)
            {
                var sym = Sized(baseSym, b.Type, new Dictionary<string, double> { ["b"] = b.B, ["h"] = b.H });
                if (!sym.IsActive) sym.Activate();
                var lv = L(b.Level);
                var line = Line.CreateBound(new XYZ(U.F(b.Start[0]), U.F(b.Start[1]), lv.Elevation),
                                            new XYZ(U.F(b.End[0]), U.F(b.End[1]), lv.Elevation));
                var inst = _doc.Create.NewFamilyInstance(line, sym, lv, StructuralType.Beam);
                Tag(inst, b.Id, b.Result, b.Utilisation);
            }
        }

        private static CurveLoop Loop(IList<double[]> pts, double z)
        {
            var loop = new CurveLoop();
            for (var i = 0; i < pts.Count; i++)
            {
                var a = pts[i]; var b = pts[(i + 1) % pts.Count];
                loop.Append(Line.CreateBound(new XYZ(U.F(a[0]), U.F(a[1]), z), new XYZ(U.F(b[0]), U.F(b[1]), z)));
            }
            return loop;
        }

        private FloorType FloorTypeFor(double thickness)
        {
            var name = $"BaC RC slab {thickness * 1000:0}mm";
            var all = new FilteredElementCollector(_doc).OfClass(typeof(FloorType)).Cast<FloorType>().ToList();
            var hit = all.FirstOrDefault(f => f.Name == name);
            if (hit != null) return hit;
            var src = all.FirstOrDefault(f => f.Name.IndexOf("Generic", StringComparison.OrdinalIgnoreCase) >= 0) ?? all.First();
            var dup = (FloorType)src.Duplicate(name);
            var cs = dup.GetCompoundStructure();
            if (cs != null && cs.LayerCount > 0)
            {
                for (var i = cs.LayerCount - 1; i > 0; i--) cs.DeleteLayer(i);
                cs.SetLayerWidth(0, U.F(thickness));
                dup.SetCompoundStructure(cs);
            }
            return dup;
        }

        private void Floors(Transaction t)
        {
            foreach (var f in _m.Floors)
            {
                var lv = L(f.Level);
                var loops = new List<CurveLoop> { Loop(f.Outline, lv.Elevation) };
                foreach (var o in f.Openings) loops.Add(Loop(o, lv.Elevation));
                var floor = Floor.Create(_doc, loops, FloorTypeFor(f.Thickness).Id, lv.Id, true, null, 0.0);
                Tag(floor, f.Id);
            }
        }

        private WallType WallTypeFor(double thickness, string kind)
        {
            var name = $"BaC {kind} {thickness * 1000:0}mm";
            var all = new FilteredElementCollector(_doc).OfClass(typeof(WallType)).Cast<WallType>().Where(w => w.Kind == WallKind.Basic).ToList();
            var hit = all.FirstOrDefault(w => w.Name == name);
            if (hit != null) return hit;
            var src = all.FirstOrDefault(w => w.Name.IndexOf("Generic", StringComparison.OrdinalIgnoreCase) >= 0) ?? all.First();
            var dup = (WallType)src.Duplicate(name);
            var cs = dup.GetCompoundStructure();
            if (cs != null && cs.LayerCount > 0)
            {
                for (var i = cs.LayerCount - 1; i > 0; i--) cs.DeleteLayer(i);
                cs.SetLayerWidth(0, U.F(thickness));
                dup.SetCompoundStructure(cs);
            }
            return dup;
        }

        private void Walls(Transaction t)
        {
            foreach (var w in _m.Walls)
            {
                var lv = L(w.BaseLevel);
                var line = Line.CreateBound(new XYZ(U.F(w.Start[0]), U.F(w.Start[1]), lv.Elevation),
                                            new XYZ(U.F(w.End[0]), U.F(w.End[1]), lv.Elevation));
                var wall = Wall.Create(_doc, line, WallTypeFor(w.Thickness, w.Kind).Id, lv.Id, U.F(w.Height), 0.0, false, false);
                Tag(wall, w.Id);
            }
        }

        private void Footings(Transaction t)
        {
            if (_m.Footings.Count == 0) return;
            var baseSym = Symbol(BuiltInCategory.OST_StructuralFoundation, "M_Footing-Rectangular", "M_Footing-Rectangular.rfa");
            var ground = _levels.Values.OrderBy(l => l.Elevation).First();
            foreach (var f in _m.Footings)
            {
                var name = $"{f.B * 1000:0} x {f.L * 1000:0} x {f.T * 1000:0}mm";
                var sym = Sized(baseSym, name, new Dictionary<string, double> { ["Width"] = f.B, ["Length"] = f.L, ["Foundation Thickness"] = f.T });
                if (!sym.IsActive) sym.Activate();
                var inst = _doc.Create.NewFamilyInstance(U.P(f.X, f.Y, f.TopElevation), sym, ground, StructuralType.Footing);
                var offset = U.F(f.TopElevation) - ground.Elevation;
                var p = inst.get_Parameter(BuiltInParameter.INSTANCE_ELEVATION_PARAM) ?? inst.LookupParameter("Height Offset From Level")
                        ?? inst.get_Parameter(BuiltInParameter.INSTANCE_FREE_HOST_OFFSET_PARAM);
                if (p != null && !p.IsReadOnly) p.Set(offset);
                Tag(inst, f.Id, f.Verified ? $"verified, {f.Result}, settlement {f.SettlementMm:0} mm" : "sized by the user, not verified", f.Utilisation);
            }
        }

        private void Rooms(Transaction t)
        {
            foreach (var r in _m.Rooms)
            {
                var room = _doc.Create.NewRoom(L(r.Level), new UV(U.F(r.Point[0]), U.F(r.Point[1])));
                room.Name = r.Name;
                room.get_Parameter(BuiltInParameter.ROOM_DEPARTMENT)?.Set(r.Use);
                _made++;
            }
        }
    }

    [Transaction(TransactionMode.Manual)]
    public sealed class ExportDwg : IExternalCommand
    {
        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
        {
            var doc = data.Application.ActiveUIDocument?.Document;
            if (doc == null) { message = "Open a project document first."; return Result.Failed; }
            var views = new FilteredElementCollector(doc).OfClass(typeof(ViewPlan)).Cast<ViewPlan>()
                .Where(v => !v.IsTemplate && (v.ViewType == ViewType.FloorPlan || v.ViewType == ViewType.EngineeringPlan))
                .Select(v => v.Id).ToList();
            if (views.Count == 0) { message = "No floor or structural plan views to export."; return Result.Failed; }
            var folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "Building-as-Code DWG");
            Directory.CreateDirectory(folder);
            var opt = new DWGExportOptions { FileVersion = ACADVersion.R2018, MergedViews = false };
            var name = string.IsNullOrEmpty(doc.Title) ? "model" : doc.Title;
            doc.Export(folder, name, views, opt);
            TaskDialog.Show("Building-as-Code", $"{views.Count} plan views exported to DWG in\n{folder}");
            return Result.Succeeded;
        }
    }

    public sealed class App : IExternalApplication
    {
        public Result OnStartup(UIControlledApplication app)
        {
            const string tab = "Building-as-Code";
            try { app.CreateRibbonTab(tab); } catch { /* tab exists */ }
            var panel = app.CreateRibbonPanel(tab, "Runs");
            var asm = typeof(App).Assembly.Location;
            panel.AddItem(new PushButtonData("BacImport", "Import\nrun", asm, typeof(ImportRun).FullName)
                { ToolTip = "Build a Building-as-Code run (model.bac-revit.json) as native Revit elements" });
            panel.AddItem(new PushButtonData("BacDwg", "Export\nDWG", asm, typeof(ExportDwg).FullName)
                { ToolTip = "Export the plan views to DWG (AutoCAD 2018)" });
            return Result.Succeeded;
        }

        public Result OnShutdown(UIControlledApplication app) => Result.Succeeded;
    }
}
