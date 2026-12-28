"""数据评测 API 路由（trusted_evaluation）。
- POST /api/v1/eval-data/run                 → multipart：CSV 文件 + {eval_dim, params} JSON
- GET  /api/v1/eval-data/tasks/{id}          → 任务状态/进度/结果
- POST /api/v1/eval-data/tasks/{id}/cancel   → 请求取消
- GET  /api/v1/eval-data/tasks               → 最近任务历史
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict

from modules.trusted_evaluation.services import data_evaluator, evaluator

_logger = logging.getLogger("api.eval")

router = APIRouter(prefix="/api/v1/eval-data", tags=["data-eval"])


def _data_dir() -> str:
    data_dir = os.environ.get(
        "EVAL_DATA_DIR",
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules", "trusted_evaluation", "eval_data", "_uploads"),
    )
    os.makedirs(data_dir, exist_ok=True)
    return data_dir


class EvalRunForm(BaseModel):
    """POST /eval/run 的表单字段模型（文件字段由路由签名承载）。

    仅作文档/占位；FastAPI 以函数签名里的 Form/File 参数为准。
    """

    model_config = ConfigDict(populate_by_name=True)


def _parse_params(raw: Optional[str]) -> dict[str, Any]:
    if not raw or not raw.strip():
        return {}
    import json

    try:
        val = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=422, detail=f"params 不是合法 JSON：{exc}") from exc
    if not isinstance(val, dict):
        raise HTTPException(status_code=422, detail="params 必须是 JSON 对象")
    return val


@router.post("/run")
async def submit_eval(
    eval_dim: str = Form(..., description="fairness_check / data_drift / text_drift / compliance_check"),
    params: Optional[str] = Form(default=None, description="评测参数 JSON 字符串"),
    csv: Optional[UploadFile] = File(default=None, description="fairness：评测数据集 CSV"),
    csv_base: Optional[UploadFile] = File(default=None, description="drift：基准 CSV"),
    csv_target: Optional[UploadFile] = File(default=None, description="drift：待测 CSV"),
    csv_ref: Optional[UploadFile] = File(default=None, description="text_drift：基准文本 CSV"),
) -> dict[str, Any]:
    params_obj = _parse_params(params)
    files: dict[str, Any] = {}
    for role, f in (
        ("csv", csv),
        ("csv_base", csv_base),
        ("csv_target", csv_target),
        ("csv_ref", csv_ref),
    ):
        if f is not None:
            files[role] = f
    data_dir = _data_dir()

    saved: dict[str, str] = {}
    task = None
    try:
        saved = await asyncio.to_thread(evaluator.prepare_uploads, eval_dim, params_obj, files, data_dir)
        task = data_evaluator.service.create_run(eval_dim, params_obj, saved, data_dir)
        data_evaluator.service.start(task.task_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        _logger.exception("eval/run 提交失败：dim=%s", eval_dim)
        raise HTTPException(status_code=500, detail=f"评测任务提交失败：{exc}") from exc
    finally:
        for f in files.values():
            try:
                f.file.close()
            except Exception: 
                pass

    assert task is not None
    _logger.info("提交数据评测任务 %s dim=%s", task.task_id, task.eval_dim)
    return {"success": True, "task_id": task.task_id, "eval_dim": task.eval_dim, "status": task.status}


@router.get("/tasks/{task_id}")
async def get_task(task_id: str) -> dict[str, Any]:
    """查询单个任务状态/进度/评测结果。"""
    payload = data_evaluator.service.payload(task_id)
    if payload is None:
        raise HTTPException(status_code=404, detail=f"任务不存在：{task_id}")
    return {"success": True, "data": payload}


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str) -> dict[str, Any]:
    """请求取消一个任务。"""
    ok = data_evaluator.service.cancel(task_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"任务不存在：{task_id}")
    return {"success": True, "data": {"task_id": task_id, "cancelled": True}}


@router.get("/tasks")
async def list_tasks(limit: int = 30) -> dict[str, Any]:
    """最近任务历史。"""
    return {"success": True, "data": data_evaluator.service.list_tasks(limit=max(1, min(int(limit), 100)))}
