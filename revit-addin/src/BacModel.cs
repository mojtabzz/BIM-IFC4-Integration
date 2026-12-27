// The Revit import file written by the Building-as-Code API (GET /api/runs/{id}/export/revit),
// schema bac.revit/1. Metres, building frame (grid axes along X and Y).
using System.Collections.Generic;
using System.Text.Json.Serialization;

namespace BuildingAsCode.Revit
{
    public sealed class BacModel
    {
        [JsonPropertyName("schema")] public string Schema { get; set; } = "";
        [JsonPropertyName("project")] public BacProject Project { get; set; } = new BacProject();
        [JsonPropertyName("georeference")] public BacGeoref Georeference { get; set; } = new BacGeoref();
        [JsonPropertyName("levels")] public List<BacLevel> Levels { get; set; } = new List<BacLevel>();
        [JsonPropertyName("grids")] public List<BacGrid> Grids { get; set; } = new List<BacGrid>();
        [JsonPropertyName("columns")] public List<BacColumn> Columns { get; set; } = new List<BacColumn>();
        [JsonPropertyName("beams")] public List<BacBeam> Beams { get; set; } = new List<BacBeam>();
        [JsonPropertyName("floors")] public List<BacFloor> Floors { get; set; } = new List<BacFloor>();
        [JsonPropertyName("walls")] public List<BacWall> Walls { get; set; } = new List<BacWall>();
        [JsonPropertyName("footings")] public List<BacFooting> Footings { get; set; } = new List<BacFooting>();
        [JsonPropertyName("rooms")] public List<BacRoom> Rooms { get; set; } = new List<BacRoom>();
    }

    public sealed class BacProject
    {
        [JsonPropertyName("name")] public string Name { get; set; } = "";
        [JsonPropertyName("run_id")] public string RunId { get; set; } = "";
        [JsonPropertyName("bundle_hash")] public string BundleHash { get; set; } = "";
        [JsonPropertyName("address")] public string Address { get; set; } = "";
    }

    public sealed class BacGeoref
    {
        [JsonPropertyName("epsg")] public int Epsg { get; set; }
        [JsonPropertyName("eastings")] public double Eastings { get; set; }
        [JsonPropertyName("northings")] public double Northings { get; set; }
        [JsonPropertyName("angle_to_true_north_deg")] public double AngleToTrueNorthDeg { get; set; }
        [JsonPropertyName("latitude")] public double Latitude { get; set; }
        [JsonPropertyName("longitude")] public double Longitude { get; set; }
    }

    public sealed class BacLevel
    {
        [JsonPropertyName("name")] public string Name { get; set; } = "";
        [JsonPropertyName("elevation")] public double Elevation { get; set; }
    }

    public sealed class BacGrid
    {
        [JsonPropertyName("name")] public string Name { get; set; } = "";
        [JsonPropertyName("start")] public double[] Start { get; set; } = new double[2];
        [JsonPropertyName("end")] public double[] End { get; set; } = new double[2];
    }

    public sealed class BacColumn
    {
        [JsonPropertyName("id")] public string Id { get; set; } = "";
        [JsonPropertyName("base_level")] public string BaseLevel { get; set; } = "";
        [JsonPropertyName("top_level")] public string TopLevel { get; set; } = "";
        [JsonPropertyName("x")] public double X { get; set; }
        [JsonPropertyName("y")] public double Y { get; set; }
        [JsonPropertyName("b")] public double B { get; set; }
        [JsonPropertyName("h")] public double H { get; set; }
        [JsonPropertyName("type")] public string Type { get; set; } = "";
        [JsonPropertyName("result")] public string Result { get; set; } = "";
        [JsonPropertyName("utilisation")] public double? Utilisation { get; set; }
    }

    public sealed class BacBeam
    {
        [JsonPropertyName("id")] public string Id { get; set; } = "";
        [JsonPropertyName("level")] public string Level { get; set; } = "";
        [JsonPropertyName("start")] public double[] Start { get; set; } = new double[2];
        [JsonPropertyName("end")] public double[] End { get; set; } = new double[2];
        [JsonPropertyName("b")] public double B { get; set; }
        [JsonPropertyName("h")] public double H { get; set; }
        [JsonPropertyName("type")] public string Type { get; set; } = "";
        [JsonPropertyName("result")] public string Result { get; set; } = "";
        [JsonPropertyName("utilisation")] public double? Utilisation { get; set; }
    }

    public sealed class BacFloor
    {
        [JsonPropertyName("id")] public string Id { get; set; } = "";
        [JsonPropertyName("level")] public string Level { get; set; } = "";
        [JsonPropertyName("outline")] public List<double[]> Outline { get; set; } = new List<double[]>();
        [JsonPropertyName("openings")] public List<List<double[]>> Openings { get; set; } = new List<List<double[]>>();
        [JsonPropertyName("thickness")] public double Thickness { get; set; }
        [JsonPropertyName("kind")] public string Kind { get; set; } = "";
    }

    public sealed class BacWall
    {
        [JsonPropertyName("id")] public string Id { get; set; } = "";
        [JsonPropertyName("kind")] public string Kind { get; set; } = "";
        [JsonPropertyName("base_level")] public string BaseLevel { get; set; } = "";
        [JsonPropertyName("start")] public double[] Start { get; set; } = new double[2];
        [JsonPropertyName("end")] public double[] End { get; set; } = new double[2];
        [JsonPropertyName("thickness")] public double Thickness { get; set; }
        [JsonPropertyName("height")] public double Height { get; set; }
    }

    public sealed class BacFooting
    {
        [JsonPropertyName("id")] public string Id { get; set; } = "";
        [JsonPropertyName("x")] public double X { get; set; }
        [JsonPropertyName("y")] public double Y { get; set; }
        [JsonPropertyName("B")] public double B { get; set; }
        [JsonPropertyName("L")] public double L { get; set; }
        [JsonPropertyName("t")] public double T { get; set; }
        [JsonPropertyName("top_elevation")] public double TopElevation { get; set; }
        [JsonPropertyName("N_design_kN")] public double? NDesign { get; set; }
        [JsonPropertyName("settlement_mm")] public double? SettlementMm { get; set; }
        [JsonPropertyName("result")] public string Result { get; set; } = "";
        [JsonPropertyName("utilisation")] public double? Utilisation { get; set; }
        [JsonPropertyName("verified")] public bool Verified { get; set; }
    }

    public sealed class BacRoom
    {
        [JsonPropertyName("level")] public string Level { get; set; } = "";
        [JsonPropertyName("name")] public string Name { get; set; } = "";
        [JsonPropertyName("use")] public string Use { get; set; } = "";
        [JsonPropertyName("point")] public double[] Point { get; set; } = new double[2];
    }
}
