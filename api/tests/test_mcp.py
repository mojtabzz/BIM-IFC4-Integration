"""Talk to the MCP server the way an AI client does: over stdio, through the MCP client library."""
import json
import os
import re
import sys
import tempfile

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def _data(result):
    """The tool's return value, from the structured result (MCP 2: structured_content)."""
    assert not result.is_error, result.content[0].text
    sc = result.structured_content
    assert sc is not None
    return sc["result"] if set(sc) == {"result"} else sc


async def _session_flow():
    env = {**os.environ, "BAC_DATA": tempfile.mkdtemp(prefix="bac-mcp-")}
    params = StdioServerParameters(command=sys.executable, args=["-m", "bac_api.mcp_server"], env=env)
    async with stdio_client(params) as streams:
        read, write = streams[0], streams[1]
        async with ClientSession(read, write) as s:
            await s.initialize()
            names = {t.name for t in (await s.list_tools()).tools}
            assert {"run_design", "propose_change", "query_checks", "diff_runs", "export_ifc"} <= names
            assert not [n for n in names if re.search(r"(^|_)(sign|approve|seal)", n)]  # only engineers sign

            intent = _data(await s.call_tool("get_example", {"example_id": "riverside"}))
            base = _data(await s.call_tool("run_design", {"intent": intent, "message": "Baseline from agent"}))
            assert base["ok"] and base["counts"]["fail"] == 0

            child = _data(await s.call_tool("propose_change", {
                "base_run_id": base["run_id"], "changes": {"site.seismic.ag_g": 0.25},
                "message": "Check a higher seismic zone"}))
            assert child["ok"] and child["parent"] == base["run_id"]
            assert child["against_base"]["counts_after"]["fail"] > 0

            fails = _data(await s.call_tool("query_checks", {"run_id": child["run_id"], "result": "fail"}))
            assert fails["matched"] == child["counts"]["fail"]

            el = _data(await s.call_tool("get_element", {"run_id": base["run_id"], "element_id": "C-A1-S1"}))
            assert el["element"]["kind"] == "column" and el["checks"]

            bad = _data(await s.call_tool("propose_change", {
                "base_run_id": base["run_id"],
                "changes": {"architecture.storeys": intent["architecture"]["storeys"] + [{"name": "L6", "height": 3.2}]},
                "message": "x"}))
            assert not bad["ok"] and any("storey 7" in e for e in bad["errors"])

            plot = [[11.33580, 44.50440], [11.33660, 44.50440], [11.33665, 44.50500], [11.33575, 44.50505]]
            moved = _data(await s.call_tool("apply_site", {
                "base_run_id": base["run_id"], "polygon_lonlat": plot, "use_as": "plot", "source": "drawn",
                "message": "Same building on a larger plot", "setback_m": 4.0}))
            assert moved["ok"] and moved["counts"]["fail"] == 0, moved
            own = _data(await s.call_tool("apply_site", {
                "base_run_id": base["run_id"], "polygon_lonlat": plot, "use_as": "footprint",
                "source": "carto-building", "ref": "overture:test", "message": "Rebuild on the existing outline"}))
            assert own["ok"] and own["massing"]["footprint_m2"] > 3000
            assert not _data(await s.call_tool("find_site", {"address": "Via Rizzoli 1, Bologna", "source": "carto"}))["ok"]

            ifc = _data(await s.call_tool("export_ifc", {"run_id": base["run_id"]}))
            assert ifc["schema"].startswith("IFC4X3") and ifc["elements"]["IfcColumn"] == 72 + 12   # columns and footing pedestals

            runs = _data(await s.call_tool("list_runs", {}))
            assert [r["author"] for r in runs][:4] == ["agent"] * 4


def test_mcp_over_stdio():
    anyio.run(_session_flow)
