"""LoRA training for voice adapters. Needs ``uv sync --group train``.

A voice is a workspace folder (config.yaml, corpus/, data/); every command
runs against the current directory, like the rest of prose-forge. Never
imported by mcp_server.py or remote_server.py (tests/test_train_isolation.py).
"""
