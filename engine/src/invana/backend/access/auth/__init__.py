"""Credentials and the chain that checks them.

- ``tokens``: short-lived access tokens (JWT) and rotating refresh tokens.
- ``api_key``: long-lived keys for scripts, agents and MCP clients.
- ``chain``: ``AuthChain``, which hands a bearer credential to the backend that
  recognises it.
"""
