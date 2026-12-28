"""数据评测任务。

任务状态：queued / running / completed / failed / cancelled。存储为进程内存，
重启即丢（与 crawl/llm_evaluator 先例一致）。
"""
from __future__ import annotations

import json
import logging
import os
import queue
import shutil
import subprocess
import sys
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from modules.trusted_evaluation.services import evaluator

_logger = logging.getLogger("modules.trusted_evaluation.data_evaluator")

# backend/ 根（含 modules/…）；子进程 cwd 用，保证 `python -m modules…` 可 import
_BACKEND_ROOT = Path(__file__).resolve().parents[3]

_TASK_ROOT_NAME = "_tasks"  # data_dir 下的任务工作目录（payload/result/输入副本随任务清理）


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class DataEvalTask:
    """一次数据评测任务（内存态）。"""

    task_id: str
    eval_dim: str                      # fairness_check/data_drift/text_drift/compliance_check
    status: str = "queued"             # queued/running/completed/failed/cancelled
    created_at: str = field(default_factory=_now)
    started_at: str = ""
    finished_at: str = ""
    params: Dict[str, Any] = field(default_factory=dict)
    workdir: str = ""                  # data_dir/_tasks/<task_id>（payload/result + 输入副本清理点）
    payload_path: str = ""             # 子进程入口读取的 payload.json
    result_path: str = ""              # 子进程写回 result.json
    saved_paths: Dict[str, str] = field(default_factory=dict)   # 上传输入文件副本（本服务负责清理）
    progress: Dict[str, Any] = field(default_factory=lambda: {"stage": "已排队", "done": 0, "total": 0})
    report: Optional[Dict[str, Any]] = None   # 评测结果（run_task 的 JSON 安全 dict）
    error: Optional[str] = None


class DataEvalService:
    """管理数据评测任务生命周期；FIFO 单 worker 串行执行子进程。"""

    def __init__(self) -> None:
        self._tasks: Dict[str, DataEvalTask] = {}
        self._queue: "queue.Queue[str]" = queue.Queue()
        self._lock = threading.Lock()
        self._cancel_events: Dict[str, threading.Event] = {}
        self._procs: Dict[str, subprocess.Popen] = {}
        self._worker: Optional[threading.Thread] = None

    def _python(self) -> str:
        return os.environ.get("EVAL_PYTHON") or sys.executable

    def create_run(
        self,
        eval_dim: str,
        params: Dict[str, Any],
        saved_paths: Dict[str, str],
        data_dir: str,
    ) -> DataEvalTask:
        dim = str(eval_dim or "").strip().lower()
        if dim not in evaluator.DIM_SPECS:
            raise ValueError(f"不支持的 eval_dim：{eval_dim!r}，可选 {sorted(evaluator.DIM_SPECS)}")

        task_id = f"evaleval_{uuid.uuid4().hex[:12]}"
        workdir = os.path.join(data_dir, _TASK_ROOT_NAME, task_id)
        task = DataEvalTask(
            task_id=task_id,
            eval_dim=dim,
            params=dict(params or {}),
            workdir=workdir,
            payload_path=os.path.join(workdir, "payload.json"),
            result_path=os.path.join(workdir, "result.json"),
            saved_paths=dict(saved_paths or {}),
            progress={"stage": "已排队", "done": 0, "total": 0},
        )
        try:
            os.makedirs(workdir, exist_ok=True)
            payload = {
                "eval_dim": dim,
                "params": task.params,
                "saved_paths": task.saved_paths,
                "data_dir": data_dir,
                "result_path": task.result_path,
            }
            with open(task.payload_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
        except Exception:
            self._discard(task)
            raise
        with self._lock:
            self._tasks[task_id] = task
            self._prune_locked()
        return task

    def _prune_locked(self) -> None:
        if len(self._tasks) <= 200:
            return
        oldest = sorted(self._tasks, key=lambda tid: self._tasks[tid].created_at)
        for tid in oldest[:50]:
            self._tasks.pop(tid, None)

    def _discard(self, task: DataEvalTask) -> None:
        for p in task.saved_paths.values():
            try:
                if p and os.path.isfile(p):
                    os.remove(p)
            except OSError:
                _logger.warning("清理任务 %s 输入副本失败：%s", task.task_id, p)
        if task.workdir:
            shutil.rmtree(task.workdir, ignore_errors=True)

    def start(self, task_id: str) -> DataEvalTask:
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"任务不存在：{task_id}")
        with self._lock:
            if task.status in ("running", "completed", "failed", "cancelled"):
                raise ValueError(f"任务已处于 {task.status}，不能重复启动")
            task.status = "running"
            task.started_at = _now()
            task.progress = {"stage": "启动评测子进程…", "done": 0, "total": 0}
        self._queue.put(task_id)
        self._ensure_worker()
        return task

    def _ensure_worker(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._worker = threading.Thread(target=self._worker_loop, name="data-eval-worker", daemon=True)
        self._worker.start()

    def get_task(self, task_id: str) -> Optional[DataEvalTask]:
        return self._tasks.get(task_id)

    def list_tasks(self, limit: int = 30) -> List[Dict[str, Any]]:
        ordered = sorted(self._tasks.values(), key=lambda t: t.created_at, reverse=True)
        return [self._summary(t) for t in ordered[:limit]]

    def _summary(self, task: DataEvalTask) -> Dict[str, Any]:
        return {
            "task_id": task.task_id,
            "eval_dim": task.eval_dim,
            "status": task.status,
            "created_at": task.created_at,
            "started_at": task.started_at,
            "finished_at": task.finished_at,
            "progress": task.progress,
            "error": task.error,
        }

    def payload(self, task_id: str) -> Optional[Dict[str, Any]]:
        task = self.get_task(task_id)
        if task is None:
            return None
        data = self._summary(task)
        # 只回显用户提交的 params；saved_paths/workdir 等服务器文件路径不外泄
        data["params"] = task.params
        data["report_dir"] = ""
        if task.report is not None:
            data["report"] = task.report
        return data

    def cancel(self, task_id: str) -> bool:
        task = self.get_task(task_id)
        if task is None:
            return False
        with self._lock:
            if task.status in ("completed", "failed", "cancelled"):
                return True
            self._cancel_events.setdefault(task_id, threading.Event()).set()
            proc = self._procs.get(task_id)
        if proc is not None:
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                _logger.warning("取消任务 %s：终止子进程失败", task_id)
        return True

    def _worker_loop(self) -> None:
        while True:
            task_id = self._queue.get()
            task = self._tasks.get(task_id)
            if task is None:
                continue
            if self._is_cancelled(task_id):
                self._finish(task, "cancelled", None, None)
                continue
            self._run_task(task)

    def _is_cancelled(self, task_id: str) -> bool:
        ev = self._cancel_events.get(task_id)
        return bool(ev and ev.is_set())

    def _run_task(self, task: DataEvalTask) -> None:
        py = self._python()
        cmd = [py, "-m", "modules.trusted_evaluation.services._data_eval_runner", task.payload_path]
        env = dict(os.environ)
        env.setdefault("PYTHONIOENCODING", "utf-8")
        env.setdefault("PYTHONUTF8", "1")
        label = evaluator.DIM_SPECS.get(task.eval_dim, {}).get("label", task.eval_dim)
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(_BACKEND_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
        except Exception as exc:  # noqa: BLE001
            _logger.exception("启动数据评测子进程失败：%s", task.task_id)
            self._finish(task, "failed", None, f"启动评测子进程失败：{exc}")
            return
        with self._lock:
            self._procs[task.task_id] = proc
            task.status = "running"
            task.progress = {"stage": f"{label}运行中…", "done": 0, "total": 0}

        tail: List[str] = []
        try:
            assert proc.stdout is not None
            for raw in proc.stdout:
                line = raw.strip()
                if not line:
                    continue
                _logger.info("[%s] %s", task.task_id, line)
                tail.append(line)
                if len(tail) > 30:
                    tail.pop(0)
                task.progress = {"stage": f"{label}运行中…", "done": 0, "total": 0, "detail": line}
                if self._is_cancelled(task.task_id):
                    proc.terminate()
            proc.wait()
        except Exception as exc:  
            _logger.exception("数据评测子进程读取失败：%s", task.task_id)
            self._finish(task, "failed", None, f"评测执行异常：{exc}")
            try:
                proc.kill()
            except Exception: 
                pass
            return
        finally:
            with self._lock:
                self._procs.pop(task.task_id, None)

        if self._is_cancelled(task.task_id):
            self._finish(task, "cancelled", None, None)
            return
        if proc.returncode != 0:
            reason = self._read_child_error(task) or (
                f"评测子进程失败（退出码 {proc.returncode}）" + ("：" + tail[-1] if tail else "")
            )
            self._finish(task, "failed", None, reason)
            return

        if not os.path.isfile(task.result_path):
            self._finish(task, "failed", None, "评测子进程未生成 result.json")
            return
        try:
            with open(task.result_path, "r", encoding="utf-8") as f:
                res = json.load(f)
        except Exception as exc:  # noqa: BLE001
            self._finish(task, "failed", None, f"评测结果解析失败：{exc}")
            return
        if not res.get("ok"):
            self._finish(task, "failed", None, res.get("error") or "评测内部错误")
            return
        self._finish(task, "completed", res.get("result"), None)

    def _read_child_error(self, task: DataEvalTask) -> Optional[str]:
        """子进程非零退出：优先取 result.json 里的 error 诊断。"""
        try:
            if os.path.isfile(task.result_path):
                with open(task.result_path, "r", encoding="utf-8") as f:
                    res = json.load(f)
                if not res.get("ok") and res.get("error"):
                    return str(res["error"])
        except Exception:  # noqa: BLE001
            pass
        return None

    def _finish(
        self,
        task: DataEvalTask,
        status: str,
        report: Optional[Dict[str, Any]],
        error: Optional[str],
    ) -> None:
        with self._lock:
            task.status = status
            task.finished_at = _now()
            task.report = report
            task.error = error
            if status == "completed":
                task.progress = {"stage": "评测完成", "done": 1, "total": 1}
            elif status == "failed":
                task.progress = {"stage": "评测失败", "done": 0, "total": 0, "detail": error}
            elif status == "cancelled":
                task.progress = {"stage": "已取消", "done": 0, "total": 0}
            self._cancel_events.pop(task.task_id, None)
        self._discard(task) 
        _logger.info("任务 %s 结束：%s error=%s", task.task_id, status, error)


service = DataEvalService()
