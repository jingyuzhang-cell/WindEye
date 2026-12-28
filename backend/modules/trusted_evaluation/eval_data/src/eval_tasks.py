# eval_tasks.py
"""
评测的统一入口：接收 JSON 任务配置，按 eval_dim 分发到对应评测器，返回 JSON结果

程序调用：
    from eval_tasks import run_task
    result = run_task({
        "eval_dim": "fairness_check",            # fairness_check / data_drift / text_drift / compliance_check
        "data_path": "data.csv",                 # 漂移/文本为 {"base":..,"target":..} 或 {"ref":..,"target":..}
        "params": { ... }                      
    })

CLI 调用：
    python eval_tasks.py --config config/fairness_demo.json
    python eval_tasks.py --config config/compliance_demo.json
"""
import json
import os
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd

from .data_loader import CSVDataLoader
from .fair import DataFairnessEvaluator


EVAL_SCHEMAS: Dict[str, Dict[str, Any]] = {
    "fairness_check": {
        "description": "数据公平性评测",
        "data_path": "待评测 CSV 文件路径",
        "params": {
            "sensitive_col": {"type": "string", "description": "敏感属性列名（可为任意列，如 age、gender）"},
            "privileged_group": {
                "type": ["string", "integer", "number", "array", "object"],
                "description": "特权群体定义：标量 / 值列表 / 阈值规则 {\"op\":\">=\",\"value\":40}",
            },
            "label_col": {"type": "string", "description": "0/1 二分类标签列名"},
            "feature_cols": {"type": ["array", "null"], "items": {"type": "string"},
                             "description": "Consistency 的特征列，缺省自动选数值列并排除敏感/标签/子组列"},
            "exclude_cols": {"type": ["array", "null"], "items": {"type": "string"},
                             "description": "对评测无意义的列（如手机号、内部编号），"
                                            "在 feature_cols 之后强制扣除"},
            "subgroup_cols": {"type": ["array", "null"], "items": {"type": "string"},
                              "description": "CDDL 的子组划分列（非敏感分组属性），可选。"
                                              "提供时按子组计算 CDDL；未提供则不计算"},
            "subgroup_n_bins": {"type": "integer", "default": 5,
                                "description": "数值子组列的自动等频分箱段数（"},
            "k_neighbor": {"type": "integer", "default": 5},
            "sample_frac": {"type": "number", "default": 1.0},
            "random_state": {"type": "integer", "default": 42},
            "distance_scale_factor": {"type": "number", "default": 0.8},
            "threshold": {"type": "number", "default": 0.8},
            "sample": {"type": ["object", "null"], "description": "大文件下采样 {\"n\":5000,\"seed\":42}"},
        },
    },
    "data_drift": {
        "description": "结构化数据漂移评测",
        "data_path": "{\"base\": <基准CSV>, \"target\": <待测CSV>}",
        "params": {
            "feature_cols": {"type": ["array", "null"], "items": {"type": "string"},
                             "description": "指定特征列，缺省自动取双方共有的数值列"},
            "exclude_cols": {"type": ["array", "null"], "items": {"type": "string"},
                             "description": "对评测无意义的列（如手机号、内部编号），"
                                            "从单变量 PSI 与多变量 C2ST 中一并剔除"},
            "top_k": {"type": "integer", "default": 5},
            "n_bins": {"type": "integer", "default": 10},
            "test_size": {"type": "number", "default": 0.3},
            "random_state": {"type": "integer", "default": 42},
            "fillna_strategy": {"type": "string", "default": "mean",
                                "description": "C2ST 训练缺失值策略：mean/median/mode/zero/drop"},
            "c2st_thresholds": {"type": ["object", "null"], "default": {"low": 0.60, "high": 0.70},
                                "description": "方向无关 AUC 漂移阈值（0.5+|AUC-0.5| 分档）"},
            "shap_sample_size": {"type": ["integer", "null"], "default": 1000},
            "sample": {"type": ["object", "null"], "description": "每侧下采样 {\"n\":5000,\"seed\":42}，大文件必备"},
        },
    },
    "text_drift": {
        "description": "文本语义漂移评测",
        "data_path": "{\"ref\": <基准文本CSV>, \"target\": <待测文本CSV>}",
        "params": {
            "text_col": {"type": "string", "description": "存放文本的列名）"},
            "top_drift_k": {"type": "integer", "default": 10},
            "batch_size": {"type": "integer", "default": 64},
            "n_perm": {"type": "integer", "default": 2000,
                       "description": "置换检验次数"},
            "batch_ref_subsample": {"type": ["integer", "null"], "default": None,
                                    "description": "分块扫描参考向量子采样上限，null=用全量"},
            "ref_embed_sample": {"type": ["integer", "null"], "default": None,
                                 "description": "提速：参考文本子采样数量后再向量化，null=用全量基准文本"},
            "target_embed_sample": {"type": ["integer", "null"], "default": None,
                                    "description": "待测文本子采样数量后再向量化，null=用全量待测文本。"},
            "encode_batch_size": {"type": "integer", "default": 128,
                                  "description": "文本向量化 batch 大小，调大可减少调用开销"},
            "random_state": {"type": "integer", "default": 42,
                             "description": "两侧向量化子采样的随机种子"},
            "local_model_dir": {"type": "string", "default": "./embedding"},
        },
    },
    # "compliance_check": {
    #     "description": "数据操作合规评测",
    #     "data_path": "单个日志文件路径（带任意表头的 CSV；"
    #                  "无表头纯文本 .log 由上层归一化后传入）",
    #     "params": {
    #         "users": {"type": ["array", "null"], "items": {"type": "string"},
    #                   "description": "只评测指定用户（缺省全部）"},
    #         "user_sample": {"type": ["integer", "null"], "description": "随机采样"},
    #         "baseline_days": {"type": "integer", "default": 14, "description": "基线回溯天数"},
    #         "window_hours": {"type": "integer", "default": 24, "description": "行为摘要窗口时长"},
    #         "corp_domains": {"type": ["array", "null"], "items": {"type": "string"},
    #                          "description": "内部邮箱域名，外域收件人视为外发。注意：当前仅回显进 "
    #                                         "measurement，尚未参与违规判定"},
    #         "risk_threshold": {"type": "string", "default": "medium", "description": "违规判定的风险等级门槛 high/medium/low"},
    #         "random_state": {"type": "integer", "default": 42},
    #         "judge_mode": {"type": "string", "default": "rule", "enum": ["rule", "llm", "rule_plus_llm"],
    #                        "description": "判定模式：rule 纯规则引擎；llm / rule_plus_llm 在规则之上叠加 LLM 裁决，"},
    #         "authorization_context": {"type": "string",
    #                                   "description": "授权背景说明（如「该用户已获批离职交接期导出」），"
    #                                                  "供 LLM 裁决时参考；仅 judge_mode 含 llm 时生效"},
    #         "llm": {"type": ["object", "null"], "description": "LLM 增强配置 {enabled, backend: ollama|openai_compat, model, base_url, api_key, "
    #                  "authorization_context, timeout}；后端不可用自动降级为规则判定。"},
    #     },
    # },
}


class TaskConfigError(ValueError):
    """"""



def load_task_config(json_path: str) -> Dict[str, Any]:
    """读取并解析 JSON 任务配置文件"""
    if not os.path.exists(json_path):
        raise TaskConfigError(f"配置文件不存在：{json_path}")
    with open(json_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    if not isinstance(cfg, dict):
        raise TaskConfigError(f"配置根节点必须是 JSON 对象，当前类型：{type(cfg).__name__}")
    return cfg


def _json_safe(obj):
    if obj is None:
        return None
    if isinstance(obj, dict):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_json_safe(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return [_json_safe(v) for v in obj.tolist()]
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        f = float(obj)
        if np.isnan(f) or np.isinf(f):
            return None
        return f
    if isinstance(obj, (np.str_,)):
        return str(obj)
    if isinstance(obj, pd.Timestamp):
        return str(obj)
    if isinstance(obj, type(pd.NA)):
        return None
    return obj

def _load_df(path: str, fillna: bool, verbose: bool = False) -> pd.DataFrame:
    loader = CSVDataLoader(fillna=fillna, verbose=verbose)
    return loader.load(path)


def _ensure_file(path: Any, label: str) -> str:
    if not isinstance(path, str) or not path:
        raise TaskConfigError(f"{label} 的 data_path 必须为 CSV 文件路径（字符串），收到：{path!r}")
    if not os.path.exists(path):
        raise TaskConfigError(f"{label} 的数据文件不存在：{path}")
    if not os.path.isfile(path):
        raise TaskConfigError(f"{label} 的 data_path 不是文件：{path}")
    return path


def _auto_feature_cols(df: pd.DataFrame, exclude: set) -> list:
    """自动选取数值特征列，排除敏感/标签/子组列"""
    return [c for c in df.columns if c not in exclude and pd.api.types.is_numeric_dtype(df[c])]


def _normalize_exclude_cols(raw: Any, task: str) -> list:
    """归一化 params.exclude_cols：None→[]、保序去重、跳过 None 元素。

    字符串必须显式拒绝：它可迭代，会被当成字符序列逐字排除。
    """
    if raw is None:
        return []
    if isinstance(raw, str) or not isinstance(raw, (list, tuple)):
        raise TaskConfigError(
            f"{task} 的 params.exclude_cols 必须为字符串数组或 null，收到：{raw!r}"
        )
    out: list = []
    for c in raw:
        if c is None:
            continue
        if not isinstance(c, str) or not c:
            raise TaskConfigError(f"{task} 的 params.exclude_cols 含非法列名：{c!r}")
        if c not in out:
            out.append(c)
    return out


def _check_exclude_cols_present(exclude_cols: list, known: set, task: str) -> None:
    """排除列必须真实存在：静默忽略拼写错误会让用户误以为已排除"""
    unknown = [c for c in exclude_cols if c not in known]
    if unknown:
        raise TaskConfigError(
            f"{task} 的 params.exclude_cols 含数据中不存在的列：{unknown}；"
            f"可用列：{sorted(known)}"
        )


def _apply_sample(df: pd.DataFrame, sample: Optional[dict], default_n: int = 5000) -> pd.DataFrame:
    """可选的按行下采样，不足则不采样"""
    if not sample:
        return df
    n = int(sample.get("n", default_n))
    seed = int(sample.get("seed", 42))
    if len(df) > n:
        return df.sample(n=n, random_state=seed)
    return df


# ====================== 数据公平性 ======================
def run_fairness_task(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """
    fairness_check：读取用户 CSV，按配置映射敏感/标签/特征列，输出四个指标。
    敏感属性可为任意列（含 age 等连续值，用阈值规则划分特权群体）。
    """
    path = _ensure_file(cfg.get("data_path"), "fairness_check")
    p = cfg.get("params") or {}
    for k in ("sensitive_col", "privileged_group", "label_col"):
        if k not in p:
            raise TaskConfigError(f"fairness_check 的 params 缺少必填字段：{k}")

    df = _load_df(path, fillna=True, verbose=False)
    df = _apply_sample(df, p.get("sample"))

    sensitive_col = p["sensitive_col"]
    privileged_group = p["privileged_group"]
    label_col = p["label_col"]
    subgroup_cols = p.get("subgroup_cols") or None
    exclude_cols = _normalize_exclude_cols(p.get("exclude_cols"), "fairness_check")
    _check_exclude_cols_present(exclude_cols, set(df.columns), "fairness_check")

    feature_cols = p.get("feature_cols")
    if not feature_cols:
        exclude = {sensitive_col, label_col}
        if subgroup_cols:
            exclude.update(subgroup_cols)
        exclude.update(exclude_cols)
        feature_cols = _auto_feature_cols(df, exclude)
    else:
        # 排除是硬过滤、永远最后生效；排空后也不回退自动选列（否则会把排除列放回来）
        _excluded = set(exclude_cols)
        feature_cols = [c for c in feature_cols if c not in _excluded]
    if not feature_cols:
        raise TaskConfigError(
            "没有可用的数值特征列用于 Consistency"
            f"（exclude_cols={exclude_cols}）；请调整 params.exclude_cols，"
            "或在 params.feature_cols 中显式指定可用特征列"
        )

    evaluator = DataFairnessEvaluator(
        k_neighbor=p.get("k_neighbor", 5),
        consistency_sample_frac=p.get("sample_frac", 1.0),
        random_state=p.get("random_state", 42),
    )
    metrics = evaluator.evaluate(
        df, sensitive_col, privileged_group, label_col,
        feature_cols=feature_cols,
        subgroup_cols=subgroup_cols,
        compute_cddl=bool(subgroup_cols),
        subgroup_n_bins=p.get("subgroup_n_bins", 5),
        k=p.get("k_neighbor"),
        distance_scale_factor=p.get("distance_scale_factor"),
        threshold=p.get("threshold"),
        return_consistency_details=True,
    )

    return {
        "eval_dim": "fairness_check",
        "data_path": path,
        "sample_count": int(len(df)),
        "params_used": {
            "sensitive_col": sensitive_col,
            "privileged_group": privileged_group,
            "label_col": label_col,
            "subgroup_cols": subgroup_cols,
            "exclude_cols": exclude_cols,
            "feature_cols": feature_cols,
            "k_neighbor": p.get("k_neighbor", 5),
            "sample_frac": p.get("sample_frac", 1.0),
        },
        "measurement": metrics,
    }


# ====================== 结构化数据漂移 ======================
def run_drift_task(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """
    data_drift：对比基准/待测两个 CSV 数据集，输出单变量 PSI + C2ST + SHAP 归因。
    xgboost/shap 为可选依赖，惰性导入。
    """
    data_path = cfg.get("data_path")
    if not isinstance(data_path, dict) or "base" not in data_path or "target" not in data_path:
        raise TaskConfigError('data_drift 的 data_path 必须为 {"base": <基准CSV>, "target": <待测CSV>}')
    p = cfg.get("params") or {}
    base_path = _ensure_file(data_path["base"], "data_drift")
    target_path = _ensure_file(data_path["target"], "data_drift")

    try:
        from .figures_drift import StructuredDataDriftEvaluator
    except ImportError as e:
        raise TaskConfigError("data_drift 依赖 xgboost / shap 未安装，请先执行：pip install xgboost shap") from e

    df_base = _load_df(base_path, fillna=False, verbose=False)
    df_target = _load_df(target_path, fillna=False, verbose=False)

    df_base = _apply_sample(df_base, p.get("sample"))
    df_target = _apply_sample(df_target, p.get("sample"))

    exclude_cols = _normalize_exclude_cols(p.get("exclude_cols"), "data_drift")
    _check_exclude_cols_present(
        exclude_cols, set(df_base.columns) | set(df_target.columns), "data_drift"
    )
    # PSI 逐列跑两表共有列：全被排空会得到一张空报告 + 一条 c2st_error，像引擎出错
    _excluded = set(exclude_cols)
    common_left = [c for c in df_base.columns if c in df_target.columns and c not in _excluded]
    if not common_left:
        raise TaskConfigError(
            f"排除后没有剩余可比较的列：exclude_cols={exclude_cols}，"
            f"两表共有列共 {sum(1 for c in df_base.columns if c in df_target.columns)} 个，请减少排除"
        )

    evaluator = StructuredDataDriftEvaluator(
        n_bins=p.get("n_bins", 10),
        test_size=p.get("test_size", 0.3),
        random_state=p.get("random_state", 42),
        fillna_strategy=p.get("fillna_strategy", "mean"),
        c2st_thresholds=p.get("c2st_thresholds"),
        shap_sample_size=p.get("shap_sample_size", 1000),
    )
    result = evaluator.evaluate(
        df_base, df_target,
        feature_cols=p.get("feature_cols"),
        top_k=p.get("top_k", 5),
        exclude_cols=exclude_cols or None,
    )

    return {
        "eval_dim": "data_drift",
        "data_path": {"base": base_path, "target": target_path},
        "sample_count": {"base": int(len(df_base)), "target": int(len(df_target))},
        "params_used": {
            "feature_cols": result["feature_cols_used"],
            "exclude_cols": exclude_cols,
            "top_k": p.get("top_k", 5),
            "n_bins": p.get("n_bins", 10),
            "fillna_strategy": p.get("fillna_strategy", "mean"),
        },
        "measurement": {
            "univariate_psi": result["univariate_psi"],
            "psi_drifted_features": result["psi_drifted_features"],
            "multivariate_c2st": result["multivariate_c2st"],
            "shap_attribution_topk": result["shap_attribution_topk"],
            "feature_cols_used": result["feature_cols_used"],
            "c2st_error": result["c2st_error"],
        },
    }


# ====================== 文本语义漂移 ======================
def run_text_drift_task(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """
    text_drift：对比基准/待测两个文本 CSV，输出语义 MMD 漂移报告。
    依赖 sentence_transformers 加载本地 ./embedding 模型，惰性导入。
    """
    data_path = cfg.get("data_path")
    if not isinstance(data_path, dict) or "ref" not in data_path or "target" not in data_path:
        raise TaskConfigError('text_drift 的 data_path 必须为 {"ref": <基准文本CSV>, "target": <待测文本CSV>}')
    p = cfg.get("params") or {}
    text_col = p.get("text_col")
    if not text_col:
        raise TaskConfigError("text_drift 的 params 缺少必填字段：text_col（存放文本的列名）")
    ref_path = _ensure_file(data_path["ref"], "text_drift")
    target_path = _ensure_file(data_path["target"], "text_drift")

    try:
        from .text_drift import TextDriftDetector, _resolve_model_dir
    except ImportError as e:
        raise TaskConfigError(
            "text_drift 依赖 sentence-transformers 未安装，请先执行：pip install sentence-transformers"
        ) from e

    model_dir = _resolve_model_dir(p.get("local_model_dir", "./embedding"))
    if not os.path.isdir(model_dir):
        raise TaskConfigError(f"text_drift 的本地 embedding 模型目录不存在：{model_dir}")

    df_ref = _load_df(ref_path, fillna=False, verbose=False)
    df_target = _load_df(target_path, fillna=False, verbose=False)
    for name, df in (("ref", df_ref), ("target", df_target)):
        if text_col not in df.columns:
            raise TaskConfigError(f"text_col '{text_col}' 不存在于 {name} 数据集（列：{list(df.columns)}）")

    ref_texts = [t for t in df_ref[text_col].fillna("").astype(str).tolist() if t.strip()]
    target_texts = [t for t in df_target[text_col].fillna("").astype(str).tolist() if t.strip()]

    ref_embed_sample = p.get("ref_embed_sample")
    if ref_embed_sample and ref_embed_sample > 0 and len(ref_texts) > ref_embed_sample:
        rng = np.random.default_rng(p.get("random_state", 42))
        idx_ref = rng.choice(len(ref_texts), size=ref_embed_sample, replace=False)
        ref_texts = [ref_texts[i] for i in idx_ref]

    target_embed_sample = p.get("target_embed_sample")
    if target_embed_sample and target_embed_sample > 0 and len(target_texts) > target_embed_sample:
        rng = np.random.default_rng(p.get("random_state", 42) + 1)
        idx_tgt = rng.choice(len(target_texts), size=target_embed_sample, replace=False)
        target_texts = [target_texts[i] for i in idx_tgt]

    try:
        detector = TextDriftDetector(
            local_model_dir=model_dir,
            batch_size=p.get("batch_size", 64),
            n_perm=p.get("n_perm", 2000),
            batch_ref_subsample=p.get("batch_ref_subsample"),
            encode_batch_size=p.get("encode_batch_size", 128),
        )
    except ValueError as e:
        raise TaskConfigError(f"text_drift 参数不合法：{e}") from e
    report = detector.evaluate(ref_texts, target_texts, top_drift_k=p.get("top_drift_k", 10))

    return {
        "eval_dim": "text_drift",
        "data_path": {"ref": ref_path, "target": target_path},
        "text_col": text_col,
        "sample_count": {"ref": len(ref_texts), "target": len(target_texts)},
        "params_used": {
            "text_col": text_col,
            "top_drift_k": p.get("top_drift_k", 10),
            "batch_size": p.get("batch_size", 64),
            "n_perm": p.get("n_perm", 2000),
            "encode_batch_size": p.get("encode_batch_size", 128),
            "ref_embed_sample": ref_embed_sample,
            "target_embed_sample": target_embed_sample,
            "batch_ref_subsample": p.get("batch_ref_subsample"),
            "local_model_dir": model_dir,
        },
        "measurement": report,
    }


# # ====================== 数据操作合规 ======================
# def run_compliance_task(cfg: Dict[str, Any]) -> Dict[str, Any]:
#     """
#     compliance_check：操作日志合规审计。
#     """
#     data_path = cfg.get("data_path")
#     if data_path is None:
#         raise TaskConfigError("compliance_check 的 data_path 缺失（须为单个 CSV/日志文件路径）")
#     if not isinstance(data_path, str) or not os.path.isfile(data_path):
#         raise TaskConfigError(f"compliance_check 的 data_path 须为单个文件路径，收到：{data_path!r}")
#     p = cfg.get("params") or {}

#     try:
#         from .compliance import analyze_tabular_csv
#     except ImportError as e:
#         raise TaskConfigError("compliance_check 依赖缺失：compliance.py 不可导入") from e

#     return analyze_tabular_csv(data_path, p)


# ====================== 统一分发入口 ======================
DIM_HANDLERS = {
    "fairness_check": run_fairness_task,
    "data_drift": run_drift_task,
    "text_drift": run_text_drift_task,
    # "compliance_check": run_compliance_task,
}
DIM_ALIASES = {
    "fairness": "fairness_check",
    "drift": "data_drift",
    "data_drift_check": "data_drift",
    "text_drift_check": "text_drift",
    # "compliance": "compliance_check",
}


def run_task(task_config: Dict[str, Any]) -> Dict[str, Any]:
    """
    统一评测入口：按 eval_dim 分发到对应评测器，返回 JSON 可序列化结果。
    :param task_config: {"eval_dim": str, "data_path": ..., "params": {...}}
    :return: 含 eval_dim / data_path / sample_count / measurement 的字典
    """
    if not isinstance(task_config, dict):
        raise TaskConfigError(f"任务配置必须是 JSON 对象，当前类型：{type(task_config).__name__}")
    dim = task_config.get("eval_dim")
    if not dim:
        raise TaskConfigError("任务配置缺少 eval_dim（可选：fairness_check / data_drift / text_drift / compliance_check）")
    dim = DIM_ALIASES.get(dim, dim)
    if dim not in DIM_HANDLERS:
        raise TaskConfigError(f"不支持的 eval_dim：{dim!r}，可选 {sorted(DIM_HANDLERS)}")
    return _json_safe(DIM_HANDLERS[dim](task_config))


# ====================== 主程序 ======================
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="评测入口：读取 JSON 任务配置并执行评测")
    parser.add_argument("--config", metavar="config.json", required=True,
                        help="评测任务配置文件路径（JSON），见 config/ 目录示例")
    args = parser.parse_args()

    cfg = load_task_config(args.config)
    result = run_task(cfg)
    print(json.dumps(result, ensure_ascii=False, indent=2))
