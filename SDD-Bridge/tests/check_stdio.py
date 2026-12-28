import asyncio
import os
from pathlib import Path
import sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

async def verify(enabled):
    entry=Path(__file__).resolve().parents[1]/"host/agent_mcp.py"
    args=["-B",str(entry)]
    paired = "--paired" in sys.argv
    if not paired:
        args += ["--config", str(Path("host.json").resolve())]
    for tool in enabled:
        args+=["--enable",tool]
    params=StdioServerParameters(command=sys.executable,args=args,env=dict(os.environ))
    async with stdio_client(params) as (r,w):
        async with ClientSession(r,w) as client:
            await client.initialize()
            found=await client.list_tools()
            assert {t.name for t in found.tools} == {"sdd_"+op for op in ["doctor","status","report",*enabled]}
            for op, body, required in [("doctor",{},"runner_host"),("status",{"id":"q1"},"answer"),
                                       ("report",{"run_id":"r1"},"cases")]:
                res=await client.call_tool("sdd_"+op,body)
                assert not res.isError and required in res.structuredContent,res
            if enabled:
                res=await client.call_tool("sdd_build",{"id":"mcp-build","task":"按测试机目标构建"})
                assert not res.isError and res.structuredContent["state"] == "queued",res
                res=await client.call_tool("sdd_ask",{"id":"qa2","question":"确认验收范围","ref":"missing"})
                assert res.isError and "NOT_FOUND" in res.content[0].text,res
                res=await client.call_tool("sdd_ask",{"id":"qa2","question":"确认验收范围","ref":"r1" if paired else "r2"})
                assert not res.isError and res.structuredContent["state"]=="queued",res
                res=await client.call_tool("sdd_run",{"build_id":"b1","profile":"smoke","run_id":"r5"})
                assert res.structuredContent["verdict"]=="pass"
    print("Local stdio MCP permissions and invocation passed",len(enabled),flush=True)

asyncio.run(verify([]))
asyncio.run(verify(["ask","build","feedback","fetch","run"]))
