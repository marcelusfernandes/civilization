"""Civilization's isolated graph runtime."""

import os

# Graphiti calls load_dotenv during import. The service uses only its own
# explicitly supplied environment and secret files.
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ.setdefault("GRAPHITI_TELEMETRY_ENABLED", "false")
