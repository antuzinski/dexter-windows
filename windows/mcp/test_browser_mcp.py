import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import dexterity_local as dl

hits = []


class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/hit":
            hits.append(1)
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"""<title>Dexterity Test</title><body style="display:grid;place-items:center;height:90vh">
        <button style="font:32px Arial;padding:35px 75px;background:#1565c0;color:white;border:0;border-radius:12px"
        onclick="this.textContent='Verified';fetch('/hit')">Validate</button>""")


server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
threading.Thread(target=server.serve_forever, daemon=True).start()
url = "http://127.0.0.1:" + str(server.server_port) + "/"
import asyncio

from mcp.client.stdio import stdio_client

from mcp import ClientSession, StdioServerParameters


async def run():
    config = StdioServerParameters(
        command=sys.executable,
        env={
            k: v
            for k, v in __import__("os").environ.items()
            if k
            in (
                "DEXTERITY_CHROME",
                "DEXTER_NO_UPDATES",
                "LOCALAPPDATA",
                "APPDATA",
                "TEMP",
                "TMP",
                "PROGRAMDATA",
                "WINDIR",
                "SYSTEMROOT",
                "USERPROFILE",
            )
        },
        args=["-B", str(dl.W.parent / "windows/mcp/dexter_windows.py")],
    )
    async with stdio_client(config) as (r, w), ClientSession(r, w) as c:
        await c.initialize()
        assert {t.name for t in (await c.list_tools()).tools} == {
            "dexter_click",
            "dexter_scroll",
            "dexter_desktop",
            "dexter_prepare",
            "dexterity_browser",
        }

        async def call(op, addr="", line="", fail=False):
            result = await c.call_tool("dexterity_browser", dict(operation=op, url=addr, instruction=line))
            print(op, result.content[0].text[:250], flush=True)
            assert result.isError == fail
            return result.content[0].text

        try:
            assert "Validate" in await call("open", url)
            assert "URL changed" in await call("run", url + "bad", "Click Validate", True)
            assert not hits
            await call("run", url, "Click the blue Validate button.")
            await asyncio.sleep(0.8)
            assert "Verified" in await call("observe")
            assert len(hits) == 1
            print("MCP browser PASS")
        finally:
            await call("close")


asyncio.run(run())
