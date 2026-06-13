"""
Configuration management for Ghost Agent.
Config file: ~/.config/ghost-agent/config.json
"""
import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

CONFIG_DIR = Path.home() / ".config" / "ghost-agent"
CONFIG_FILE = CONFIG_DIR / "config.json"
HISTORY_FILE = CONFIG_DIR / "history.json"
SESSIONS_DIR = CONFIG_DIR / "sessions"

DEFAULT_CONFIG: Dict[str, Any] = {
    "default_provider": "openai",
    "providers": {
        "openai": {
            "type": "openai_compatible",
            "base_url": "https://api.openai.com/v1",
            "api_key": "",
            "model": "gpt-4o-mini",
            "max_tokens": 4096,
        },
        "ollama": {
            "type": "openai_compatible",
            "base_url": "http://localhost:11434/v1",
            "api_key": "ollama",
            "model": "gemma3:1b",
            "max_tokens": 4096,
        },
        "llamacpp": {
            "type": "openai_compatible",
            "base_url": "http://localhost:8080/v1",
            "api_key": "none",
            "model": "local",
            "max_tokens": 2048,
        },
        "openrouter": {
            "type": "openai_compatible",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key": "",
            "model": "google/gemma-3-12b-it:free",
            "max_tokens": 4096,
        },
    },
    "agent": {
        "system_prompt": (
            "You are Ghost, a capable AI assistant running inside iSH on iOS. "
            "You have access to shell, file, and search tools. "
            "Use them thoughtfully to complete tasks. "
            "When you use a tool, wait for its output before continuing. "
            "Be concise but complete."
        ),
        "max_iterations": 20,
        "enable_tools": True,
    },
    "tui": {
        "theme": "dark",
        "show_token_count": True,
        "wrap_width": 0,  # 0 = terminal width
        "scroll_speed": 3,
    },
}


def ensure_config_dir() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)


def load_config() -> Dict[str, Any]:
    ensure_config_dir()
    if not CONFIG_FILE.exists():
        save_config(DEFAULT_CONFIG)
        return DEFAULT_CONFIG.copy()
    try:
        with open(CONFIG_FILE) as f:
            data = json.load(f)
        # Deep merge with defaults so new keys are always present
        merged = _deep_merge(DEFAULT_CONFIG, data)
        return merged
    except (json.JSONDecodeError, OSError):
        return DEFAULT_CONFIG.copy()


def save_config(config: Dict[str, Any]) -> None:
    ensure_config_dir()
    with open(CONFIG_FILE, "w") as f:
        json.dump(config, f, indent=2)


def _deep_merge(base: Dict, override: Dict) -> Dict:
    result = base.copy()
    for k, v in override.items():
        if k in result and isinstance(result[k], dict) and isinstance(v, dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result


def get_provider_config(config: Dict, name: Optional[str] = None) -> Dict:
    name = name or config.get("default_provider", "openai")
    providers = config.get("providers", {})
    if name not in providers:
        raise ValueError(f"Unknown provider '{name}'. Available: {list(providers)}")
    pc = providers[name].copy()
    # Allow env-var override for API keys
    env_key = f"GHOST_{name.upper()}_API_KEY"
    if os.environ.get(env_key):
        pc["api_key"] = os.environ[env_key]
    # Also check generic OPENAI_API_KEY for openai provider
    if name == "openai" and os.environ.get("OPENAI_API_KEY"):
        pc["api_key"] = os.environ["OPENAI_API_KEY"]
    if name == "openrouter" and os.environ.get("OPENROUTER_API_KEY"):
        pc["api_key"] = os.environ["OPENROUTER_API_KEY"]
    return pc
