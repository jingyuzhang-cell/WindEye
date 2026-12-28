from __future__ import annotations

import json
import os
import time
from pathlib import Path
from threading import Lock
from typing import Any

_STORE_DIR = Path(__file__).resolve().parents[2] / "report_outputs" / "analysis_cache"
_LOCK = Lock()


def _ttl_seconds() -> int:
    try:
        return max(300, int(os.getenv("GOVERNANCE_ANALYSIS_TTL_SECONDS", "3600")))
    except ValueError:
        return 3600


def _path_for(analysis_id: str) -> Path:
    safe_id = "".join(ch for ch in analysis_id if ch.isalnum() or ch in "-_")
    if not safe_id or safe_id != analysis_id:
        raise ValueError("invalid analysis_id")
    return _STORE_DIR / f"{safe_id}.json"


def put_analysis(analysis_id: str, payload: dict[str, Any]) -> None:
    record = {
        "analysis_id": analysis_id,
        "created_at": time.time(),
        "payload": payload,
    }
    path = _path_for(analysis_id)
    with _LOCK:
        _STORE_DIR.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_suffix(".tmp")
        temp_path.write_text(
            json.dumps(record, ensure_ascii=False, default=str),
            encoding="utf-8",
        )
        temp_path.replace(path)


def get_analysis(analysis_id: str) -> dict[str, Any] | None:
    path = _path_for(analysis_id)
    if not path.is_file():
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        created_at = float(record.get("created_at", 0.0) or 0.0)
        if time.time() - created_at > _ttl_seconds():
            path.unlink(missing_ok=True)
            return None
        payload = record.get("payload")
        return payload if isinstance(payload, dict) else None
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None
