"""End-to-end MCP and Dexter with synthetic pixels. Never clicks or opens a browser."""
import asyncio
import base64
import io
import json
import sys
from urllib.request import Request, urlopen
from urllib.parse import urlsplit
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image, ImageDraw
from pathlib import Path
SCRIPT = Path(__file__).resolve().parents[1] / "outputs/dexter-windows/dexter_windows.py"


async def main():
    async with stdio_client(StdioServerParameters(command=sys.executable,args=["-B",str(SCRIPT)])) as (r,w), ClientSession(r,w) as c:
        await c.initialize()
        async def call(name,**kw):
            result=await c.call_tool(name,kw)
            assert not result.isError,result.content
            return result
        queued=await call("dexter_chat", id="probe", text="test", locate_only=True)
        url=queued.structuredContent["relay_url"]
        def post(**obj):
            req=Request(url,data=json.dumps(obj).encode(),headers={"Content-Type":"application/json",
                        "Origin":"http://"+urlsplit(url).netloc})
            with urlopen(req,timeout=85) as stream:
                return json.load(stream)
        try:
            s=post(op="next")
            assert s["step"]["action"]=="type"
            post(op="commit",lease=s["lease"])
            post(op="done",lease=s["lease"])
            s=post(op="next")
            assert s["step"]["action"]=="locate"
            img=Image.new("RGB",(84,84),"white")
            d=ImageDraw.Draw(img)
            d.ellipse((18,18,65,65),fill="#153ea4")
            d.line((29,42,55,42),fill="white",width=4)
            d.line((44,32,55,42,44,52),fill="white",width=4)
            out=io.BytesIO()
            img.save(out,format="JPEG")
            point=post(lease=s["lease"],label="Отправить",rect=[18,18,48,48],
                       clip=[0,0,84,84],data=base64.b64encode(out.getvalue()).decode())
            assert "x" in point or point.get("error")=="miss",point
            running=await call("dexter_report")
            assert len(running.content)==1 and running.structuredContent["status"]=="running"
            post(op="fail",reason="changed",lease=s["lease"])
            held=await call("dexter_report")
            assert held.structuredContent==dict(status="held",reason="changed",id="probe-send")
            assert len(held.content)==2 and held.content[1].type=="image"
            assert Image.open(io.BytesIO(base64.b64decode(held.content[1].data))).size==(48,48)
            assert (await c.call_tool("dexter_chat",dict(id="probe",text="test"))).isError
            print("Real model and MCP: no image while running, 48x48 button on simulated failure, retry blocked")
        finally:
            end=await call("dexter_close")
            assert end.structuredContent["closed"] and end.structuredContent["predictions"]==1

if __name__=="__main__":
    asyncio.run(main())
