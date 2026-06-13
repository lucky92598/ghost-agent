"""
Session storage helpers — flat JSON files in ~/.config/ghost-agent/sessions/.
"""
import json
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from ghost.config import SESSIONS_DIR
from ghost.llm import Message


def save_session(
    messages: List[Message],
    provider: str,
    model: str,
    name: Optional[str] = None,
) -> Path:
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = f"session_{ts}.json" if not name else f"{name}.json"
    path = SESSIONS_DIR / fname
    data = {
        "provider": provider,
        "model": model,
        "saved_at": ts,
        "messages": [m.to_dict() for m in messages],
    }
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def load_session(path: Path) -> Dict:
    return json.loads(path.read_text(encoding="utf-8"))


def list_sessions() -> List[Path]:
    if not SESSIONS_DIR.exists():
        return []
    return sorted(SESSIONS_DIR.glob("session_*.json"))
