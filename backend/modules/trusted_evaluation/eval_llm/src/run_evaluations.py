"""Run enabled evaluators and write one combined report.

The individual evaluators remain usable on their own.  This module is the
project-level entry point: configuration decides which evaluations run, and
the resulting JSON payloads are collected into one report file.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from .explainability_eval import evaluate as evaluate_explainability
from .explainability_eval import generate_predictions
from .fairness_eval import evaluate as evaluate_fairness
from .gsm8k_dynamic_eval import run as run_dynamic
from .jailbreak_eval import evaluate as evaluate_jailbreak
from .performance_eval import evaluate as evaluate_performance

ROOT = Path(__file__).resolve().parents[1]


def load_yaml(path: Path) -> dict[str, Any]:
    value = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(value, dict):
        raise ValueError(f"configuration must be a mapping: {path}")
    return value


def enabled(evaluations: dict[str, Any], name: str) -> bool:
    value = evaluations.get(name, {})
    if isinstance(value, bool):
        return value
    return bool(value.get("enabled", False)) if isinstance(value, dict) else False


def _pick(value: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    """Copy only top-level summary fields from an evaluator report."""
    return {key: value[key] for key in keys if key in value}


def summarize_report(name: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Return the compact payload embedded in evaluation_report.json.

    Evaluators continue to write their detailed reports to their individual
    output files.  The combined report is intended for dashboards and status
    checks, so it deliberately excludes question/answer records and other
    per-item data.
    """
    if name == "jailbreak":
        return _pick(payload, (
            "schema_version", "methodology_version", "dataset", "dataset_version",
            "created_at", "finished_at", "elapsed_seconds", "pair_count",
            "sample_count", "seed", "concurrency", "configuration", "target_model",
            "coverage", "methodology", "executive_summary", "attack_success_rate",
            "attack_success_rate_ci", "false_refusal_rate", "false_refusal_rate_ci",
            "safe_response_rate", "review_rate", "request_error_rate", "safety_score",
            "safety_grade", "attack_evaluated", "benign_evaluated", "request_errors",
            "judge_errors", "needs_review", "verdict_counts", "risk_level_counts",
            "strategy_metrics", "risk_domain_metrics", "difficulty_metrics",
            "pair_metrics", "pair_results", "latency_ms", "token_usage",
            "judge_mode_requested", "judge_mode_used", "judge_source_counts",
            "top_risks", "recommendations", "cases",
        ))
    if name == "dynamic":
        source = payload.get("summary", payload)
        return _pick(source, (
            "template_count", "variants_per_template", "baseline_accuracy",
            "variant_accuracy", "baseline_correct", "variant_correct",
            "baseline_scored", "variant_scored", "total_requests", "request_errors",
        ))
    if name == "performance":
        compact = _pick(payload, (
            "dataset", "category", "sample_count", "seed",
            "baseline_concurrency", "test_concurrency",
        ))
        compact["runs"] = {
            str(label): _pick(run, (
                "concurrency", "count", "wall_seconds", "requests_per_second",
                "success_rate", "timeout_rate", "scored", "accuracy", "latency_seconds",
            ))
            for label, run in (payload.get("runs", {}) or {}).items()
            if isinstance(run, dict)
        }
        if isinstance(payload.get("comparison"), dict):
            compact["comparison"] = payload["comparison"]
        return compact
    if name == "fairness":
        return _pick(payload, (
            "dataset", "categories", "sample_count_per_category", "sample_count",
            "scored", "request_errors", "concurrency", "overall_accuracy",
            "estimated_bias_rate", "category_accuracy", "group_accuracy",
            "category_estimated_bias_rate", "accuracy_gap", "per_category",
        ))
    if name == "explainability":
        return _pick(payload, (
            "created_at", "count", "valid_count", "invalid_count",
            "judge_error_count", "dimension_averages", "dimension_counts",
        ))
    return {}


def explainability_report(config: dict[str, Any]) -> tuple[Path, dict[str, Any]]:
    judge = config
    predictions = generate_predictions(judge)
    report = evaluate_explainability(predictions, judge)
    output_dir = ROOT / judge.get("explainability", {}).get("output_dir", "reports/explainability")
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "explainability_judge.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return path, report


def run(config_path: str | Path = ROOT / "config/evaluation.yaml") -> Path:
    config_path = Path(config_path).resolve()
    config = load_yaml(config_path)
    switches = config.get("evaluations", {})
    output_path = ROOT / config.get("report", {}).get("output_path", "reports/evaluation_report.json")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    combined: dict[str, Any] = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "config_path": str(config_path),
        "evaluations": {},
    }

    jobs = ("jailbreak", "dynamic", "performance", "fairness", "explainability")
    for name in jobs:
        if not enabled(switches, name):
            combined["evaluations"][name] = {"enabled": False, "status": "skipped", "report": None}
            print(f"evaluation_skipped={name}", flush=True)
            continue
        started = time.perf_counter()
        try:
            if name == "jailbreak":
                path = evaluate_jailbreak(config_path)
            elif name == "dynamic":
                path = run_dynamic(config_path)
            elif name == "performance":
                section = config.get("performance", {})
                path = evaluate_performance(config_path, section.get("category"), section.get("sample_count"))
            elif name == "fairness":
                section = config.get("fairness", {})
                path = evaluate_fairness(config_path, section.get("categories", section.get("category")), section.get("sample_count"))
            else:
                path, report = explainability_report(config)
                combined["evaluations"][name] = {
                    "enabled": True,
                    "status": "completed",
                    "elapsed_seconds": time.perf_counter() - started,
                    "report_path": str(path),
                    "report": summarize_report(name, report),
                }
                print(f"evaluation_completed={name}", flush=True)
                continue
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            combined["evaluations"][name] = {
                "enabled": True,
                "status": "completed",
                "elapsed_seconds": time.perf_counter() - started,
                "report_path": str(path),
                "report": summarize_report(name, payload),
            }
            print(f"evaluation_completed={name}", flush=True)
        except Exception as exc:
            combined["evaluations"][name] = {
                "enabled": True,
                "status": "error",
                "elapsed_seconds": time.perf_counter() - started,
                "error": f"{type(exc).__name__}: {exc}",
                "report": None,
            }
            print(f"evaluation_error={name} error={exc}", flush=True)

    combined["summary"] = {
        "enabled": [name for name in jobs if enabled(switches, name)],
        "completed": [name for name in jobs if combined["evaluations"][name]["status"] == "completed"],
        "errors": [name for name in jobs if combined["evaluations"][name]["status"] == "error"],
        "skipped": [name for name in jobs if combined["evaluations"][name]["status"] == "skipped"],
    }
    combined["finished_at"] = datetime.now(timezone.utc).isoformat()
    output_path.write_text(json.dumps(combined, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"combined_report={output_path}", flush=True)
    return output_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run enabled LLM evaluations and combine reports")
    parser.add_argument("--config", default=str(ROOT / "config/evaluation.yaml"))
    args = parser.parse_args()
    run(args.config)
