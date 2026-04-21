import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

load_dotenv()

_CONFIG_PATH = Path(__file__).parent / "config.yaml"
_config_cache: dict | None = None


def get_config() -> dict:
    global _config_cache
    if _config_cache is None:
        with open(_CONFIG_PATH) as f:
            _config_cache = yaml.safe_load(f)
    return _config_cache


def reload_config() -> dict:
    global _config_cache
    _config_cache = None
    return get_config()


def validate_env() -> str:
    key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY environment variable is required but not set.\n"
            "Copy .env.example to .env and add your Anthropic API key."
        )
    return key
