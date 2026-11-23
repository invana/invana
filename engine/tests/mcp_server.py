"""A real MCP server for the tests: one read tool, one destructive tool, behind a token.

Built with the SDK's own server, served over streamable HTTP by uvicorn in a
thread on a free local port::

    url, stop = start_mcp_server()   # http://127.0.0.1:<port>/mcp, on a free port unless one is given
    stop()
"""

import socket
import threading
import time
from collections.abc import Callable

import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

MCP_TOKEN = "test-token"


def free_port() -> int:
    """A local port nothing listens on yet."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _flights() -> MCPServer:
    server = MCPServer("flights", version="1.0.0")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True), structured_output=True)
    def find_flight(code: str) -> dict[str, str]:
        """Find a flight by its code."""
        return {"code": code, "from": "LHR", "to": "JFK"}

    @server.tool(annotations=ToolAnnotations(destructive_hint=True))
    def cancel_flight(code: str) -> str:
        """Cancel a flight."""
        return f"cancelled {code}"

    return server


def start_mcp_server(port: int | None = None) -> tuple[str, Callable[[], None]]:
    """Start the server; return its URL and a function that stops it. Requests without ``MCP_TOKEN`` get 401."""
    app = _flights().streamable_http_app(stateless_http=True, json_response=True)

    async def guarded(scope, receive, send) -> None:
        if scope["type"] == "http" and dict(scope["headers"]).get(b"authorization") != f"Bearer {MCP_TOKEN}".encode():
            await send({"type": "http.response.start", "status": 401, "headers": [(b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": b"unauthorized"})
            return
        await app(scope, receive, send)

    port = port or free_port()
    server = uvicorn.Server(uvicorn.Config(guarded, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)

    def stop() -> None:
        server.should_exit = True
        thread.join(5)

    return f"http://127.0.0.1:{port}/mcp", stop


if __name__ == "__main__":
    # Serve until stopped, for Studio's end-to-end specs: python -m tests.mcp_server 8199
    import sys

    serve_url, _ = start_mcp_server(int(sys.argv[1]) if len(sys.argv) > 1 else None)
    print(serve_url, flush=True)
    threading.Event().wait()
