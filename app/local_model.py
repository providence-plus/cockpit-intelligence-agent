"""Endpoint of the optional local model used for tool selection and visual notes.

The demo runs without a model: every step falls back to deterministic rules.
Point ``COCKPIT_LOCAL_MODEL_URL`` at any OpenAI-compatible local chat server to
let the model pick a tool instead.
"""
import os

DEFAULT_ENDPOINT = "http://127.0.0.1:11434/api/chat"


def endpoint() -> str:
    """Chat endpoint of the local model service."""
    return os.getenv("COCKPIT_LOCAL_MODEL_URL", "").strip() or DEFAULT_ENDPOINT


def model_name(default: str = "") -> str:
    """Configured model name, or ``default`` when no model is configured."""
    for name in ("COCKPIT_LOCAL_MODEL", "COCKPIT_AGENT_OLLAMA_MODEL"):
        value = os.getenv(name, "").strip()
        if value:
            return value
    return default
