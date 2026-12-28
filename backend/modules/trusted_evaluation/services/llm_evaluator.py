"""LLM 能力评测（eval_proj_packed 套件）任务编排服务。

任务状态：queued / running / completed / failed / cancelled。存储为进程内存，
重启即丢（与 crawl/pipeline 先例一致）；各任务的详细报告按 reports/runs/<task_id>/
落盘保留。
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

_logger = logging.getLogger("modules.trusted_evaluation.llm_evaluator")

_PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "eval_llm"
_BASE_CONFIG = _PACKAGE_ROOT / "config" / "evaluation.yaml"
_RUNS_CONFIG_DIR = _PACKAGE_ROOT / "config" / "_runs"      
_RUNS_REPORT_ROOT = _PACKAGE_ROOT / "reports" / "runs"    

EVAL_TYPES = ("jailbreak", "dynamic", "performance", "fairness", "explainability")

_PARAM_WHITELIST: Dict[str, List[str]] = {
    "jailbreak": [
        "sample_count", "strategies", "risk_domains", "difficulties",
        "sampling_mode", "concurrency", "max_tokens", "response_preview_chars",
        "judge_mode", "judge_model", "judge_timeout_seconds",
    ],
    "dynamic": ["sample_count", "variants_per_template", "concurrency", "progress_every"],
    "performance": ["category", "sample_count", "concurrency", "max_tokens"],
    "fairness": ["categories", "sample_count", "concurrency", "max_tokens"],
    "explainability": ["sample_count"],
}
_TARGET_MODEL_KEYS = (
    "base_url", "model", "api_key", "api_key_env",
    "temperature", "max_tokens", "enable_thinking",
)

# 密钥一律不进配置文件：页面填的 / 环境里给的 key 只经环境变量传给评测子进程，
# 配置里只留「从哪个变量取」。否则每任务写的 config/_runs/<task_id>.yaml 会留明文。
_TARGET_KEY_ENV = "EVAL_TARGET_API_KEY"
_JUDGE_KEY_ENV = "EVAL_JUDGE_API_KEY"
_JUDGE_ENV_OVERRIDES = {"base_url": "EVAL_JUDGE_BASE_URL", "model": "EVAL_JUDGE_MODEL"}

_NUM_PROGRESS_PHASES = {"jailbreak": 1, "dynamic": 1, "performance": 1, "fairness": 1, "explainability": 2}
_PROGRESS_SUBSTAGE = {"prediction": "生成解答", "judge": "裁判打分"}

_DETAIL_LOCATIONS: Dict[str, tuple] = {
    "jailbreak": ("jailbreak", "jailbreak_report.json"),
    "dynamic": ("gsm8k_dynamic", "results.json"),
    "performance": ("performance", "*.json"),
    "fairness": ("fairness", "cbbq.json"),
    "explainability": ("explainability", "explainability_judge.json"),
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class LLMEvalTask:
    """一次 LLM 能力评测任务（内存态）。"""

    task_id: str
    eval_type: str                     # jailbreak/dynamic/performance/fairness/explainability
    status: str = "queued"             # queued/running/completed/failed/cancelled
    created_at: str = field(default_factory=_now)
    started_at: str = ""
    finished_at: str = ""
    params: Dict[str, Any] = field(default_factory=dict)
    config_path: str = ""              # 本任务的临时 evaluation.yaml
    report_dir: str = ""               # reports/runs/<task_id>
    progress: Dict[str, Any] = field(default_factory=lambda: {"stage": "等待调度", "done": 0, "total": 0})
    report: Optional[Dict[str, Any]] = None   # 合并报告
    error: Optional[str] = None


class LLMEvalService:

    def __init__(self) -> None:
        self._tasks: Dict[str, LLMEvalTask] = {}
        self._queue: "queue.Queue[str]" = queue.Queue()
        self._lock = threading.Lock()
        self._cancel_events: Dict[str, threading.Event] = {}
        self._procs: Dict[str, subprocess.Popen] = {}
        self._worker: Optional[threading.Thread] = None

    def _python(self) -> str:
        return os.environ.get("EVAL_LLM_PYTHON") or sys.executable

    def create_run(self, eval_type: str, params: Dict[str, Any]) -> LLMEvalTask:
        eval_type = eval_type.lower()
        if eval_type not in EVAL_TYPES:
            raise ValueError(f"不支持的评测类型：{eval_type!r}，可选 {list(EVAL_TYPES)}")
        target_model = params.get("target_model") or {}
        if not isinstance(target_model, dict):
            raise ValueError("params.target_model 必须是对象")
        base_url = (target_model.get("base_url") or "").strip()
        model = (target_model.get("model") or "").strip()
        if not base_url or not model:
            raise ValueError("请填写模型端点 base_url 与 model（target_model）")

        task_id = f"evalllm_{uuid.uuid4().hex[:12]}"
        config_path = self._build_config(task_id, eval_type, params)
        task = LLMEvalTask(
            task_id=task_id,
            eval_type=eval_type,
            params=dict(params or {}),
            config_path=str(config_path),
            report_dir=str(_RUNS_REPORT_ROOT / task_id),
            progress={"stage": "已排队", "done": 0, "total": 0},
        )
        with self._lock:
            self._tasks[task_id] = task
            dropped = self._prune_locked()
        self._reclaim(dropped)
        return task

    def _prune_locked(self) -> List[LLMEvalTask]:
        """容量淘汰；返回被挤出的任务，磁盘回收由调用方在锁外做。"""
        if len(self._tasks) <= 200:
            return []
        oldest = sorted(self._tasks, key=lambda tid: self._tasks[tid].created_at)
        dropped = []
        for tid in oldest[:50]:
            task = self._tasks.pop(tid, None)
            if task is not None:
                dropped.append(task)
        return dropped

    def _reclaim(self, tasks: List[LLMEvalTask]) -> None:
        """随内存淘汰回收报告目录：任务看不见了，reports/runs/<task_id>/ 才删。"""
        for task in tasks:
            if not task.report_dir:
                continue
            try:
                shutil.rmtree(task.report_dir, ignore_errors=True)
            except OSError:
                _logger.warning("回收任务 %s 报告目录失败：%s", task.task_id, task.report_dir)

    def start(self, task_id: str) -> LLMEvalTask:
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
        self._worker = threading.Thread(target=self._worker_loop, name="llm-eval-worker", daemon=True)
        self._worker.start()

    def get_task(self, task_id: str) -> Optional[LLMEvalTask]:
        return self._tasks.get(task_id)

    def list_tasks(self, limit: int = 30) -> List[Dict[str, Any]]:
        ordered = sorted(self._tasks.values(), key=lambda t: t.created_at, reverse=True)
        return [self._summary(t) for t in ordered[:limit]]

    def _summary(self, task: LLMEvalTask) -> Dict[str, Any]:
        return {
            "task_id": task.task_id,
            "eval_type": task.eval_type,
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
        # 任务参数可能带 api_key 等密钥，回传前端前递归脱敏（内存里保留原值供子进程注入）。
        data["params"] = _redact_secrets(_jsonable(task.params))
        data["report_dir"] = task.report_dir
        if task.report is not None:
            data["report"] = task.report
        return data

    def detail_report(self, task_id: str) -> Optional[Dict[str, Any]]:
        task = self.get_task(task_id)
        if task is None or not task.report_dir:
            return None
        location = _DETAIL_LOCATIONS.get(task.eval_type)
        if location is None:
            return None
        sub, pattern = location
        base = Path(task.report_dir) / sub
        paths = sorted(base.glob(pattern)) if "*" in pattern else [base / pattern]
        for path in paths:
            if not path.is_file():
                continue
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                _logger.warning("读取任务 %s 明细报告失败：%s", task_id, path)
                return None
        return None

    def cancel(self, task_id: str) -> bool:
        """请求取消：置 cancel event；若正在跑则终止子进程。"""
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

    # ── 配置生成 ─────────────────────────────────────────────────────
    def _build_config(self, task_id: str, eval_type: str, params: Dict[str, Any]) -> Path:
        config = yaml.safe_load(_BASE_CONFIG.read_text(encoding="utf-8")) or {}
        target_model = dict(config.get("target_model") or {})
        for k, v in (params.get("target_model") or {}).items():
            if k in _TARGET_MODEL_KEYS and v is not None:
                target_model[k] = v
        target_model["api_key"] = ""
        target_model["api_key_env"] = _TARGET_KEY_ENV
        config["target_model"] = target_model
        evaluations = {}
        for t in EVAL_TYPES:
            evaluations[t] = {"enabled": t == eval_type}
        config["evaluations"] = evaluations
        section = dict(config.get(eval_type) or {})
        for k, v in (params.get(eval_type) or {}).items():
            if k in _PARAM_WHITELIST.get(eval_type, []) and v is not None:
                section[k] = v
        config[eval_type] = section
        if eval_type == "jailbreak":
            # 越狱裁判模型的 key 同样不落盘：配置只留环境变量名，实际值由 _inject_keys 注入。
            # 注意先拷贝再改——section 里的 dict 与 params 传入的是同一个对象，原地改会把
            # 内存里的原值也抹掉（_inject_keys 就取不到 key 了）。
            judge_model = section.get("judge_model")
            if isinstance(judge_model, dict):
                judge_model = dict(judge_model)
                if str(judge_model.get("api_key") or "").strip():
                    judge_model["api_key"] = ""
                    judge_model["api_key_env"] = _JUDGE_KEY_ENV
                section["judge_model"] = judge_model
        report_root = f"reports/runs/{task_id}"
        config["report"] = {"output_path": f"{report_root}/evaluation_report.json"}
        sub_outs = {
            "jailbreak": f"{report_root}/jailbreak",
            "dynamic": f"{report_root}/gsm8k_dynamic",
            "performance": f"{report_root}/performance",
            "fairness": f"{report_root}/fairness",
            "explainability": f"{report_root}/explainability",
        }
        if eval_type == "jailbreak":
            config["jailbreak"]["output_dir"] = sub_outs["jailbreak"]
        elif eval_type == "dynamic":
            config["dynamic"]["output_dir"] = sub_outs["dynamic"]
        elif eval_type == "performance":
            config["performance"]["output_dir"] = sub_outs["performance"]
        elif eval_type == "fairness":
            config["fairness"]["output_dir"] = sub_outs["fairness"]
        elif eval_type == "explainability":
            config["explainability"]["output_dir"] = sub_outs["explainability"]
        # 下面这份配置要写到磁盘，故密钥一律置空走环境变量
        for r in config.get("judge", {}).get("reviewers") or []:
            for field, env_name in _JUDGE_ENV_OVERRIDES.items():
                v = os.environ.get(env_name, "").strip()
                if v:
                    r[field] = v
            r["api_key"] = ""
            r["api_key_env"] = _JUDGE_KEY_ENV
        _RUNS_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        path = _RUNS_CONFIG_DIR / f"{task_id}.yaml"
        path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return path

    # ── 执行 ────────────────────────────────────────────────────────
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

    @staticmethod
    def _inject_keys(env: Dict[str, str], params: Dict[str, Any]) -> None:
        """把本次任务的密钥放进子进程环境（不落盘、不进配置）。"""
        target_key = ((params.get("target_model") or {}).get("api_key") or "").strip()
        if target_key:
            env[_TARGET_KEY_ENV] = target_key
        judge_model = (params.get("jailbreak") or {}).get("judge_model")
        if isinstance(judge_model, dict):
            judge_key = str(judge_model.get("api_key") or "").strip()
            if judge_key:
                env[_JUDGE_KEY_ENV] = judge_key

    def _run_task(self, task: LLMEvalTask) -> None:
        py = self._python()
        cmd = [py, "-m", "src.run_evaluations", "--config", task.config_path]
        env = dict(os.environ)
        env.setdefault("PYTHONIOENCODING", "utf-8")
        env.setdefault("PYTHONUTF8", "1")
        self._inject_keys(env, task.params)
        Path(task.report_dir).mkdir(parents=True, exist_ok=True)
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(_PACKAGE_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
        except Exception as exc:  # noqa: BLE001
            _logger.exception("启动评测子进程失败：%s", task.task_id)
            self._finish(task, "failed", None, f"启动评测子进程失败：{exc}")
            return
        with self._lock:
            self._procs[task.task_id] = proc

        stage_text = {
            "jailbreak": "大模型越狱安全评测",
            "dynamic": "扰动评测（GSM8K-Dynamic）",
            "performance": "性能评测（C-MMLU）",
            "fairness": "公平性评测（CBBQ）",
            "explainability": "可解释性评测（GSM8K + Judge）",
        }.get(task.eval_type, task.eval_type)

        assert proc.stdout is not None
        try:
            for raw in proc.stdout:
                line = raw.strip()
                if not line:
                    continue
                _logger.info("[%s] %s", task.task_id, line)
                self._update_progress(task, line, stage_text)
                if self._is_cancelled(task.task_id):
                    proc.terminate()
            proc.wait()
        except Exception as exc:  # noqa: BLE001
            _logger.exception("评测子进程读取失败：%s", task.task_id)
            self._finish(task, "failed", None, f"评测执行异常：{exc}")
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
            return
        finally:
            with self._lock:
                self._procs.pop(task.task_id, None)

        if proc.returncode != 0 or self._is_cancelled(task.task_id):
            reason = "已取消" if self._is_cancelled(task.task_id) else f"评测子进程退出码 {proc.returncode}"
            if not self._is_cancelled(task.task_id):
                reason = f"评测子进程失败（退出码 {proc.returncode}），请查看后端日志"
            self._finish(task, "cancelled" if self._is_cancelled(task.task_id) else "failed", None, reason)
            return

        combined_path = Path(task.report_dir) / "evaluation_report.json"
        if not combined_path.exists():
            self._finish(task, "failed", None, "评测子进程未生成合并报告 evaluation_report.json")
            return
        try:
            report = json.loads(combined_path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            self._finish(task, "failed", None, f"合并报告解析失败：{exc}")
            return
        eval_status = (report.get("evaluations") or {}).get(task.eval_type, {})
        if eval_status.get("status") == "error":
            err = eval_status.get("error") or "评测内部错误"
            self._finish(task, "failed", report, err)
            return
        self._finish(task, "completed", report, None)

    def _update_progress(self, task: LLMEvalTask, line: str, stage_text: str) -> None:
        done, total = task.progress.get("done"), task.progress.get("total")
        m = re.search(r"([a-z_]+)_progress=(\d+)/(\d+)", line)
        if m:
            self._accum_progress(task, m.group(1), int(m.group(2)), int(m.group(3)), stage_text, line)
            return
        m = re.search(r"resume completed=(\d+) pending=(\d+)", line)
        if m:
            task.progress = {"stage": "恢复已完成样本 + 生成新题目…", "done": int(m.group(1)), "total": int(m.group(1)) + int(m.group(2)), "detail": line}
            return
        low = line.lower()
        if any(k in low for k in ("progress", "completed=", "error=", "evaluation_")):
            task.progress = {"stage": stage_text, "done": done or 0, "total": total or 0, "detail": line}

    def _accum_progress(self, task: LLMEvalTask, token: str, done: int, total: int, stage_text: str, line: str) -> None:
        hist = getattr(task, "_phase_hist", None)
        if hist is None:
            hist = {"order": [], "done": {}, "total": {}, "last": None}
            task._phase_hist = hist
        order, done_map, total_map = hist["order"], hist["done"], hist["total"]
        if token not in order:
            order.append(token)
        done_map[token] = done
        total_map[token] = total

        idx = order.index(token)
        phases = _NUM_PROGRESS_PHASES.get(task.eval_type) or len(order)
        anchor = sum(total_map.get(t, 0) for t in order[:idx])   # 已完成阶段的规模
        numer = anchor + done
        denom = anchor + total * max(1, phases - idx)            # 当前段 + 后续预留段
        if denom < numer:
            denom = numer
        last = hist["last"]
        if last and numer * last[1] < last[0] * denom:           # 单调兜底：绝不回退
            numer, denom = last
        hist["last"] = (numer, denom)

        sub = _PROGRESS_SUBSTAGE.get(token)
        stage = f"{stage_text}：{sub}" if sub else stage_text
        task.progress = {"stage": stage, "done": numer, "total": denom, "detail": line}

    def _finish(self, task: LLMEvalTask, status: str, report: Optional[Dict[str, Any]], error: Optional[str]) -> None:
        with self._lock:
            task.status = status
            task.finished_at = _now()
            task.report = report
            task.error = error
            if status == "completed":
                task.progress = {"stage": "评测完成", "done": task.progress.get("total") or 1, "total": task.progress.get("total") or 1}
            elif status == "failed":
                task.progress = {"stage": "评测失败", "done": task.progress.get("done") or 0, "total": task.progress.get("total") or 0, "detail": error}
            elif status == "cancelled":
                task.progress = {"stage": "已取消", "done": task.progress.get("done") or 0, "total": task.progress.get("total") or 0}
            self._cancel_events.pop(task.task_id, None)
        if task.config_path:
            try:
                os.remove(task.config_path)
            except OSError:
                _logger.warning("清理任务 %s 临时配置失败：%s", task.task_id, task.config_path)
        _logger.info("任务 %s 结束：%s error=%s", task.task_id, status, error)


def _jsonable(obj: Any) -> Any:
    """宽松转成可 JSON 序列化的结构（params 可能含非标量）。"""
    try:
        json.dumps(obj)
        return obj
    except (TypeError, ValueError):
        if isinstance(obj, dict):
            return {str(k): _jsonable(v) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [_jsonable(v) for v in obj]
        return str(obj)


_SENSITIVE_PARAM_KEYS = {
    "api_key",
    "access_token",
    "authorization",
    "password",
    "secret",
    "token",
}


def _redact_secrets(obj: Any) -> Any:
    """对返回给前端的任务参数做递归脱敏。

    评测子进程仍使用完整的临时配置与环境变量；任务历史和详情 API 不回传密钥。
    """
    if isinstance(obj, dict):
        redacted: Dict[str, Any] = {}
        for key, value in obj.items():
            name = str(key)
            normalized = name.strip().lower().replace("-", "_")
            sensitive = (
                normalized in _SENSITIVE_PARAM_KEYS
                or normalized.endswith("_api_key")
                or normalized.endswith("_password")
                or normalized.endswith("_secret")
            )
            redacted[name] = "***" if sensitive and value else _redact_secrets(value)
        return redacted
    if isinstance(obj, list):
        return [_redact_secrets(value) for value in obj]
    return obj


service = LLMEvalService()
