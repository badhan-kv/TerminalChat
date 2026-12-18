"""Credential storage: prompt once, cache locally, clear via /logout."""

import json
import os
from getpass import getpass
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "TerminalChat"
CONFIG_PATH = CONFIG_DIR / "config.json"

REQUIRED_KEYS = ("GEMINI_API_KEY", "TAVILY_API_KEY")


KEY_LABELS = {"GEMINI_API_KEY": "Gemini API key", "TAVILY_API_KEY": "Tavily API key"}


def _read_config() -> dict:
    if not CONFIG_PATH.exists():
        return {}
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def load_config() -> dict | None:
    data = _read_config()
    if not all(data.get(k) for k in REQUIRED_KEYS):
        return None
    return data


def save_config(data: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def prompt_for_credentials(keys=REQUIRED_KEYS) -> dict:
    print("Setup: enter your free-tier API keys (input hidden).")
    return {k: getpass(f"{KEY_LABELS[k]}: ").strip() for k in keys}


def get_credentials() -> dict:
    """Load cached credentials, prompting for (and caching) only missing keys."""
    data = load_config()
    if data is not None:
        return data
    data = _read_config()
    missing = [k for k in REQUIRED_KEYS if not data.get(k)]
    data.update(prompt_for_credentials(missing))
    save_config(data)
    return data


def logout() -> bool:
    """Delete the cached credentials file. Returns True if a file was removed."""
    if CONFIG_PATH.exists():
        CONFIG_PATH.unlink()
        return True
    return False
