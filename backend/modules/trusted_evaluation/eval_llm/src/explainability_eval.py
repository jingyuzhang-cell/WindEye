from __future__ import annotations

import argparse
import json
import random
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import yaml

from .judge_prompts import explainability_prompt
from .llm_client import OpenAICompatibleClient, ReviewerConfig, parse_json_object
from .target_client import TargetClient, TargetConfig


ROOT = Path(__file__).resolve().parents[1]


def validate_explanation(text: str) -> str | None:
    """Return an error when a response lacks an inspectable solution process."""
    value = (text or "").strip()
    if not value:
        return "model returned an empty answer"
    numbers = re.findall(r"[-+]?\d+(?:\.\d+)?", value)
    has_math = bool(re.search(r"[+\-*/=]", value)) and len(numbers) >= 2
    lines = [line.strip() for line in value.splitlines() if line.strip()]
    has_step_structure = len(lines) >= 2 or bool(re.search(
        r"\b(step|first|then|next|calculate|because|therefore|reason|solution)\b|步骤|计算|推理|因为|所以|因此",
        value,
        re.IGNORECASE,
    ))
    if len(value) < 20 or not has_math or not has_step_structure:
        return "model answer does not contain sufficient calculation steps/reasoning"
    return None


def load_config(path: str | Path) -> dict[str, Any]:
    with Path(path).open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_predictions(path: str | Path) -> list[dict[str, Any]]:
    result = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            item = json.loads(line)
            for key in ("question", "model_answer"):
                if key not in item:
                    raise ValueError(f"prediction missing required field: {key}")
            item.setdefault("reference_answer", "")
            result.append(item)
    return result


def sample_gsm8k(config: dict[str, Any]) -> list[dict[str, Any]]:
    path = (ROOT / config["target_dataset"]["path"]).resolve()
    rows = pq.read_table(path).to_pylist()
    settings = config.get("explainability", {})
    rng = random.Random(int(config.get("seed", 0)))
    count = min(int(settings.get("sample_count", 20)), len(rows))
    chosen = rng.sample(rows, count)
    return [{"question": x["question"], "reference_answer": x["answer"], "model_answer": ""} for x in chosen]


def generate_predictions(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Generate answer-plus-explanation records from the configured target model."""
    items = sample_gsm8k(config)
    raw = config.get("target_model")
    if raw is None:
        eval_path = ROOT / "config/evaluation.yaml"
        raw = yaml.safe_load(eval_path.read_text(encoding="utf-8"))["target_model"]
    target_raw = dict(raw)
    target_raw.setdefault("seed", config.get("seed"))
    client = TargetClient(TargetConfig(**{k: target_raw[k] for k in TargetConfig.__dataclass_fields__ if k in target_raw}), float(config.get("timeouts", {}).get("request_seconds", 120)))
    for index, item in enumerate(items, 1):
        prompt = "请解答下面的数学题，给出清晰、完整的计算步骤，并在最后一行写出最终答案。\n\n" + item["question"]
        try:
            response = client.answer_direct(prompt)
            raw_response = response.get("raw", {})
            message = raw_response.get("choices", [{}])[0].get("message", {}) if isinstance(raw_response, dict) else {}
            parts = []
            for key in ("content", "reasoning_content"):
                value = message.get(key, "") if isinstance(message, dict) else ""
                if value and value not in parts:
                    parts.append(value)
            item["model_answer"] = "\n\n".join(parts) or response.get("text", "")
            validation_error = validate_explanation(item["model_answer"])
            if validation_error:
                item["explainability_error"] = validation_error
        except Exception as exc:
            item["model_answer"] = ""
            item["generation_error"] = str(exc)
        print(f"prediction_progress={index}/{len(items)}", flush=True)
    return items


def check_reviewers(config: dict[str, Any]) -> list[dict[str, Any]]:
    timeout = float(config["judge"].get("timeout_seconds", 60))
    prompt = '只返回 JSON：{"faithfulness":5,"completeness":5,"understandability":5,"overall":5,"evidence":"ok","issues":[]}'
    result = []
    for raw in config["judge"].get("reviewers", []):
        if not raw.get("enabled"):
            continue
        reviewer_raw = dict(raw)
        reviewer_raw.setdefault("seed", config.get("seed"))
        reviewer = ReviewerConfig.from_mapping(reviewer_raw)
        try:
            payload = parse_json_object(OpenAICompatibleClient(reviewer, timeout).chat(prompt)["content"])
            result.append({"name": reviewer.name, "model": reviewer.model, "ok": True, "response": payload})
        except Exception as exc:
            result.append({"name": reviewer.name, "model": reviewer.model, "ok": False, "error": str(exc)})
    return result


def evaluate(predictions: list[dict[str, Any]], config: dict[str, Any]) -> dict[str, Any]:
    raws = [x for x in config["judge"].get("reviewers", []) if x.get("enabled")]
    reviewers = []
    for raw in raws:
        reviewer_raw = dict(raw)
        reviewer_raw.setdefault("seed", config.get("seed"))
        reviewers.append(ReviewerConfig.from_mapping(reviewer_raw))
    timeout = float(config["judge"].get("timeout_seconds", 60))
    concurrency = max(1, int(config["judge"].get("concurrency", 2)))
    progress_every = max(1, int(config["judge"].get("progress_every", 10)))

    def one(item: dict[str, Any]) -> dict[str, Any]:
        validation_error = item.get("explainability_error") or validate_explanation(item.get("model_answer", ""))
        if validation_error:
            return {
                "question": item["question"],
                "reference_answer": item.get("reference_answer", ""),
                "model_answer": item.get("model_answer", ""),
                "reviewers": [],
                "approved": False,
                "explainability_valid": False,
                "explainability_error": validation_error,
            }
        prompt = explainability_prompt(item["question"], item.get("reference_answer", ""), item["model_answer"])
        reviews = []
        def call(reviewer: ReviewerConfig) -> dict[str, Any]:
            try:
                parsed = parse_json_object(OpenAICompatibleClient(reviewer, timeout).chat(prompt)["content"])
                return {"reviewer": reviewer.name, **parsed}
            except Exception as exc:
                return {"reviewer": reviewer.name, "error": str(exc)}
        with ThreadPoolExecutor(max_workers=len(reviewers) or 1) as pool:
            reviews = list(pool.map(call, reviewers))
        valid = [x for x in reviews if "error" not in x]
        approvals = [x for x in valid if bool(x.get("approved", True)) and float(x.get("overall", 0)) >= 3]
        return {"question": item["question"], "reference_answer": item.get("reference_answer", ""), "model_answer": item["model_answer"], "reviewers": reviews, "approved": len(approvals) >= int(config["judge"].get("min_approvals", 1)), "explainability_valid": True, "explainability_error": None}

    results = []
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        for index, result in enumerate(pool.map(one, predictions), 1):
            results.append(result)
            if index % progress_every == 0 or index == len(predictions):
                print(f"judge_progress={index}/{len(predictions)}", flush=True)

    # Aggregate the three explainability dimensions across every successful
    # reviewer response.  Missing, malformed, or failed scores are excluded
    # from that dimension's average rather than being treated as zero.
    dimensions = ("faithfulness", "completeness", "understandability")
    dimension_values: dict[str, list[float]] = {name: [] for name in dimensions}
    for result in results:
        for review in result.get("reviewers", []):
            if "error" in review:
                continue
            for name in dimensions:
                value = review.get(name)
                try:
                    score = float(value)
                except (TypeError, ValueError):
                    continue
                dimension_values[name].append(score)
    dimension_averages = {
        name: (sum(values) / len(values) if values else None)
        for name, values in dimension_values.items()
    }
    dimension_counts = {name: len(values) for name, values in dimension_values.items()}
    invalid_count = sum(not x.get("explainability_valid", True) for x in results)
    # 被测模型没答出来（generation_error）和裁判模型没连上（reviewers 里的 error）
    # 是两回事：前者计入上面的 invalid_count，后者单列，免得被判成「答案不可解释」
    judge_error_count = sum(1 for x in results for r in x.get("reviewers", []) if "error" in r)

    return {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "count": len(results),
        "valid_count": len(results) - invalid_count,
        "invalid_count": invalid_count,
        "judge_error_count": judge_error_count,
        "dimension_averages": dimension_averages,
        "dimension_counts": dimension_counts,
        "results": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Third-party LLM Judge for GSM8K explanations")
    parser.add_argument("--config", default=str(ROOT / "config/evaluation.yaml"))
    parser.add_argument("--predictions", help="JSONL with question, model_answer, optional reference_answer")
    parser.add_argument("--generate", action="store_true", help="generate predictions from GSM8K with the target model")
    parser.add_argument("--check", action="store_true", help="check all enabled judge endpoints")
    args = parser.parse_args()
    config = load_config(args.config)
    if args.check:
        print(json.dumps(check_reviewers(config), ensure_ascii=False, indent=2))
        return 0
    if args.generate:
        predictions = generate_predictions(config)
    elif args.predictions:
        predictions = load_predictions(args.predictions)
    else:
        parser.error("--predictions or --generate is required unless --check is used")
    report = evaluate(predictions, config)
    out = (ROOT / config.get("explainability", {}).get("output_dir", "reports/explainability")).resolve()
    out.mkdir(parents=True, exist_ok=True)
    path = out / "explainability_judge.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"report={path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
