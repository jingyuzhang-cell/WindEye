"""数据评测任务子进程入口（python -m modules.trusted_evaluation.services._data_eval_runner <payload.json>）。

"""
from __future__ import annotations

import json
import sys
from typing import Any


def _write_result(path: str, obj: dict[str, Any]) -> None:
    if not path:
        return
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def _jsonable(obj: Any) -> Any:
    try:
        json.dumps(obj)
        return obj
    except (TypeError, ValueError):
        pass
    try:
        from fastapi.encoders import jsonable_encoder
        return jsonable_encoder(obj)
    except Exception:  # noqa: BLE001
        return str(obj)


def _main() -> int:
    if len(sys.argv) < 2:
        sys.stderr.write("用法：_data_eval_runner <payload.json>\n")
        return 2
    payload_path = sys.argv[1]
    try:
        with open(payload_path, "r", encoding="utf-8") as f:
            payload = json.load(f)
    except Exception as exc:  
        sys.stderr.write(f"读取 payload 失败：{exc}\n")
        return 2

    result_path = payload.get("result_path") or ""
    try:
        from modules.trusted_evaluation.services import evaluator
        result = evaluator.run_saved_paths(
            payload.get("eval_dim"),
            payload.get("params") or {},
            payload.get("saved_paths") or {},
            payload.get("data_dir"),
        )
    except Exception as exc:  
        _write_result(result_path, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
        return 1

    _write_result(result_path, {"ok": True, "result": _jsonable(result)})
    return 0


if __name__ == "__main__":
    sys.exit(_main())
