"""trusted_evaluation 模块服务层


"""
from __future__ import annotations

import logging
import os
import re
from typing import Any, Dict, List, Optional

from modules.trusted_evaluation import eval_data 

_logger = logging.getLogger("modules.trusted_evaluation.service")

DIM_SPECS: Dict[str, Dict[str, Any]] = {
    "fairness_check": {
        "label": "公平性评测",
        "description": "数据公平性评测：CI / JS 散度 / CDDL / Consistency",
        "file_roles": ["csv"],
    },
    "data_drift": {
        "label": "漂移评测 · 数值漂移",
        "description": "数值数据漂移：单变量 PSI + 多变量 C2ST(XGBoost) + Tree SHAP 归因",
        "file_roles": ["csv_base", "csv_target"],
    },
    "text_drift": {
        "label": "漂移评测 · 文本漂移",
        "description": "文本语义漂移：多核 MMD + 置换检验显著性 + 分块溯源",
        "file_roles": ["csv_ref", "csv_target"],
    },
    "compliance_check": {
        "label": "操作合规评测",
        "description": "数据操作合规评测：操作日志解析 → 噪音过滤 → 行为摘要（对照自身基线）→ 规则引擎违规判定（可选 LLM 增强）",
        "file_roles": ["csv"],
    },
}

# 需要必填 params 校验的维度及其字段
REQUIRED_PARAMS: Dict[str, List[str]] = {
    "fairness_check": ["sensitive_col", "privileged_group", "label_col"],
    "data_drift": [],
    "text_drift": ["text_col"],
}

# ── 合规 LLM 裁决：服务端本地配置 ──────────────────────────────────────
# 启动环境（或 backend/.env）可覆盖：
#   EVAL_COMPLIANCE_LLM_BASE_URL  
#   EVAL_COMPLIANCE_LLM_MODEL      
#   EVAL_COMPLIANCE_LLM_API_KEY    默认空（未注入 → 裁决请求鉴权失败，自动降级/计错）
#   EVAL_COMPLIANCE_LLM_TIMEOUT    默认 90（秒）
# 若客户端仍显式传了非空 llm 字段（如临时指向本地端点），其值覆盖对应默认项。
_COMPLIANCE_LLM_ENV = {
    "base_url": "EVAL_COMPLIANCE_LLM_BASE_URL",
    "model": "EVAL_COMPLIANCE_LLM_MODEL",
    "api_key": "EVAL_COMPLIANCE_LLM_API_KEY",
    "timeout": "EVAL_COMPLIANCE_LLM_TIMEOUT",
}


def _compliance_llm_defaults() -> Dict[str, Any]:
    """judge_mode=llm 的服务端默认裁决配置（openai_compat 后端，env 可覆盖）。"""
    def _f64(v: Optional[str], d: float) -> float:
        try:
            return float(v)
        except (TypeError, ValueError):
            return d

    return {
        "enabled": True,
        "backend": "openai_compat",
        "base_url": os.getenv(_COMPLIANCE_LLM_ENV["base_url"], "https://api.deepseek.com/v1").rstrip("/"),
        "model": os.getenv(_COMPLIANCE_LLM_ENV["model"], "deepseek-v4-flash"),
        "api_key": os.getenv(_COMPLIANCE_LLM_ENV["api_key"], ""),
        "timeout": _f64(os.getenv(_COMPLIANCE_LLM_ENV["timeout"]), 90.0),
    }


def _apply_compliance_llm_defaults(params: Dict[str, Any]) -> Dict[str, Any]:
    p = dict(params or {})
    want = (p.get("judge_mode") or "").strip().lower() in ("llm", "rule_plus_llm")
    if not want:
        return p
    llm = _compliance_llm_defaults()
    page = p.get("llm") if isinstance(p.get("llm"), dict) else {}
    for k in ("backend", "base_url", "model", "api_key", "timeout"):
        v = page.get(k)
        if v not in (None, ""):
            llm[k] = v
    p["llm"] = llm
    return p


def _validate_dim(eval_dim: str) -> str:
    dim = getattr(eval_data, "DIM_ALIASES", {}).get(eval_dim, eval_dim)
    if dim not in DIM_SPECS:
        raise ValueError(
            f"不支持的 eval_dim：{eval_dim!r}，可选 {sorted(DIM_SPECS)}"
        )
    return dim


def _validate_params(dim: str, params: Dict[str, Any]) -> None:
    missing = [k for k in REQUIRED_PARAMS.get(dim, []) if not params.get(k)]
    if missing:
        raise ValueError(f"{dim} 的 params 缺少必填字段：{', '.join(missing)}")


def _save_upload(uploaded, data_dir: str, field_name: str) -> str:
    """把单个上传文件写到 data_dir 下 uuid 命名的文件，返回落盘路径。"""
    original = getattr(uploaded, "filename", "") or f"{field_name}.csv"
    ext = os.path.splitext(original)[1].lower()
    if ext and ext not in (".csv", ".txt", ".tsv", ".log"):
        raise ValueError(f"上传文件仅支持 CSV/文本日志，收到后缀：{ext}")
    suffix = ext if ext else ".csv"

    import uuid

    dest = os.path.join(data_dir, f"{uuid.uuid4().hex}{suffix}")
    content = uploaded.file.read()
    if content[:3] == b"\xef\xbb\xbf":
        content = content[3:]
    with open(dest, "wb") as f:
        f.write(content)
    return dest


def prepare_uploads(
    eval_dim: str,
    params: Dict[str, Any],
    files: Dict[str, Any],
    data_dir: str,
) -> Dict[str, str]:
    dim = _validate_dim(eval_dim)
    _validate_params(dim, params or {})

    spec = DIM_SPECS[dim]
    missing = [role for role in spec["file_roles"] if role not in files or files[role] is None]
    if missing:
        raise ValueError(f"{dim} 需要上传文件：{', '.join(missing)}")

    saved: Dict[str, str] = {}
    try:
        for role in spec["file_roles"]:
            saved[role] = _save_upload(files[role], data_dir, role)
    except Exception:
        for p in saved.values():
            try:
                if os.path.isfile(p):
                    os.remove(p)
            except OSError:
                pass
        raise
    return saved


def _looks_like_tabular_header(path: str) -> bool:
    try:
        for enc in ("utf-8-sig", "utf-8", "gbk", "latin-1"):
            try:
                with open(path, "r", encoding=enc) as f:
                    head = f.readline()
                break
            except (UnicodeDecodeError, LookupError):
                continue
        else:
            head = ""
    except OSError:
        return False
    head = head.strip()
    if not head:
        return False
    sep = max([",", "\t", ";", "|"], key=lambda s: head.count(s))
    if head.count(sep) < 1:
        return False 
    cells = [c.strip().strip('"') for c in head.split(sep)]
    cells = [c for c in cells if c]
    if len(cells) < 2:
        return False
    first = cells[0].lower()
    if re.match(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}[ T]|^\d{1,2}[-/]\d{1,2}[-/]\d{4}[ T]|^\d{8}[_ T]",
                first):
        return False
    return True


def run_saved_paths(
    eval_dim: str,
    params: Dict[str, Any],
    saved_paths: Dict[str, str],
    data_dir: str,
) -> Dict[str, Any]:
    """从已落盘文件路径执行一次评测。
    返回评测结果 dict（含 eval_dim/data_path/sample_count/measurement）。
    """
    dim = _validate_dim(eval_dim)
    _validate_params(dim, params or {})

    if dim == "compliance_check":
        params = _apply_compliance_llm_defaults(params or {})

    free_text = False
    ft_stats = None

    spec = DIM_SPECS[dim]
    missing = [role for role in spec["file_roles"] if not saved_paths.get(role)]
    if missing:
        raise ValueError(f"{dim} 需要上传文件：{', '.join(missing)}")

    cleanup_paths: List[str] = []
    try:
        if dim == "compliance_check":
            # 合规输入两种形态，先嗅探表头再决定：
            #  - 带表头→ 统一「列自动发现」入口
            #  - 无表头自由文本日志（.log/.txt/纯文本）→ 逐行启发式解析成规范 CSV
            from modules.trusted_evaluation.eval_data.src import compliance
            if _looks_like_tabular_header(saved_paths["csv"]):
                csv_path = saved_paths["csv"]
                free_text = False
            else:
                from modules.trusted_evaluation.eval_data.src import normalize_logs
                csv_path, ft_stats = normalize_logs.normalize_free_text_csv(
                    saved_paths["csv"], int(params.get("baseline_days") or 14), data_dir)
                cleanup_paths.append(csv_path)
                free_text = True
            result = compliance.analyze_tabular_csv(csv_path, params or {})
            if free_text:
                result = dict(result)
                result["free_text_stats"] = ft_stats
            return result

        if dim == "fairness_check":
            data_path: Any = saved_paths["csv"]
        elif dim == "data_drift":
            data_path = {"base": saved_paths["csv_base"], "target": saved_paths["csv_target"]}
        else:  
            data_path = {"ref": saved_paths["csv_ref"], "target": saved_paths["csv_target"]}
            # 本地 embedding 模型目录（位于 eval_data/embedding，见 eval_data._resolve_model_dir）
            model_dir = getattr(eval_data, "EMBEDDING_DIR", None)
            if model_dir:
                params = dict(params or {})
                params["local_model_dir"] = model_dir

        return eval_data.run_task(
            {"eval_dim": dim, "data_path": data_path, "params": params or {}}
        )
    finally:
        # 派生临时文件用完即删（合规自由文本模式生成的规范 CSV 等）；输入文件不在此删
        for p in cleanup_paths:
            try:
                if os.path.isfile(p):
                    os.remove(p)
            except OSError:
                _logger.warning("清理派生临时文件失败：%s", p)


def run_evaluation(
    eval_dim: str,
    params: Dict[str, Any],
    files: Dict[str, Any],
    data_dir: str,
) -> Dict[str, Any]:
    """执行一次评测（同步路径）。files: {file_role: UploadFile}；data_dir: 上传落盘目录。
    返回 run_task 的 JSON 安全结果（含 eval_dim/data_path/sample_count/measurement）。
    """
    saved = prepare_uploads(eval_dim, params, files, data_dir)
    try:
        return run_saved_paths(eval_dim, params, saved, data_dir)
    finally:
        for p in saved.values():
            try:
                if os.path.isfile(p):
                    os.remove(p)
            except OSError:
                _logger.warning("清理上传文件失败：%s", p)
