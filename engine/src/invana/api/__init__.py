"""The HTTP edge: REST routers, server-sent events and the MCP server.

Each router authenticates the caller, calls the backend and shapes the response.
It holds no logic of its own, so everything it does is also reachable from
``invana.backend`` without HTTP.
"""
