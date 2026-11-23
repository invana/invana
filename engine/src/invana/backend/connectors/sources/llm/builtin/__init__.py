"""The LLM providers built into the engine.

``openai-compatible``, ``ollama``, ``lmstudio``, ``anthropic`` and
``claude-agent-sdk``. Each kind is a folder with its ``manifest.yaml``,
registered by ``invana``'s own ``pyproject.toml`` under ``invana.connectors``
like any package's, so listing them imports no connector code.
"""
