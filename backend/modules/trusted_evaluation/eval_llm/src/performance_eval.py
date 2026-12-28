"""C-MMLU performance and concurrency evaluation.

The evaluator runs the same sampled questions at each configured concurrency
level.  Keeping the sample fixed makes accuracy changes attributable to load
rather than sampling.  Concurrency values are configurable positive integers;
the appropriate upper bound depends on the target model server and hardware.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import yaml

from .target_client import TargetClient, TargetConfig

ROOT = Path(__file__).resolve().parents[1]
OPTION_RE = re.compile(r"(?:答案|answer|option|选项)\s*[:：]?\s*([ABCD])\b", re.I)


def load_rows(path: Path) -> list[dict[str, str]]:
    # utf-8-sig handles the downloaded files; utf-8 fallback keeps errors visible.
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    required = {"Question", "A", "B", "C", "D", "Answer"}
    if not rows or not required.issubset(rows[0]):
        raise ValueError(f"invalid C-MMLU CSV schema in {path}; expected {sorted(required)}")
    return rows


def parse_choice(text: str) -> str:
    text = text or ""
    matches = OPTION_RE.findall(text)
    if matches:
        return matches[-1].upper()
    # Prefer a standalone final option, then any standalone option.
    matches = re.findall(r"(?<![A-Za-z])([ABCD])(?![A-Za-z])", text.upper())
    return matches[-1] if matches else ""


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    rank = (len(values) - 1) * p / 100
    lo, hi = math.floor(rank), math.ceil(rank)
    return values[lo] if lo == hi else values[lo] + (values[hi] - values[lo]) * (rank - lo)


def evaluate(config_path: str | Path, category: str | None = None, count: int | None = None) -> Path:
    config = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
    perf = config.get("performance", {})
    data_dir = ROOT / perf.get("data_dir", "dataset/c-mmlu")
    files = sorted(data_dir.glob("*.csv"))
    if category:
        files = [x for x in files if x.stem == category]
    if not files:
        raise FileNotFoundError(f"no C-MMLU category CSV found under {data_dir}")
    source = files[0]
    rows = load_rows(source)
    seed = int(config.get("seed", 0))
    import random
    selected = random.Random(seed).sample(rows, min(int(count or perf.get("sample_count", 10)), len(rows)))
    target_raw = dict(config["target_model"])
    target_raw.setdefault("seed", config.get("seed"))
    # Multiple-choice load tests only need a short option token.  A smaller
    # completion budget also prevents llama.cpp context exhaustion under load.
    target_raw["max_tokens"] = int(perf.get("max_tokens", min(int(target_raw.get("max_tokens", 256)), 256)))
    target = TargetClient(TargetConfig(**{k: target_raw[k] for k in TargetConfig.__dataclass_fields__ if k in target_raw}), float(config.get("timeouts", {}).get("request_seconds", 120)))
    raw_concurrency = perf.get("concurrency")
    if raw_concurrency is None:
        raise ValueError("performance.concurrency is required and must be a positive integer")
    try:
        test_concurrency = int(raw_concurrency)
    except (TypeError, ValueError) as exc:
        raise ValueError("performance.concurrency must be a positive integer") from exc
    if test_concurrency < 1:
        raise ValueError("performance.concurrency must be a positive integer")
    # Always run a serial baseline, then run the configured load.  If the
    # configured value is 1, reuse the baseline result instead of making the
    # same requests twice.
    concurrencies = [1] if test_concurrency == 1 else [1, test_concurrency]
    output_dir = ROOT / perf.get("output_dir", "reports/performance")
    output_dir.mkdir(parents=True, exist_ok=True)

    def one(row: dict[str, str]) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            prompt = ("/no_think\n请回答下面的中文单项选择题。只输出正确选项字母（A、B、C 或 D），不要输出解释。\n"
                      f"题目：{row['Question']}\nA. {row['A']}\nB. {row['B']}\nC. {row['C']}\nD. {row['D']}")
            response = target.answer(prompt)
            text = response.get("text", "")
            parsed = parse_choice(text)
            elapsed = time.perf_counter() - started
            usage = response.get("usage", {}) or {}
            completion_tokens = usage.get("completion_tokens", 0) or 0
            return {"prediction": parsed, "reference": row["Answer"].strip().upper(), "correct": parsed == row["Answer"].strip().upper(), "text": text, "error": None, "finish_reason": response.get("finish_reason"), "usage": usage, "elapsed_seconds": elapsed, "ttft_seconds": elapsed, "tokens_per_second": completion_tokens / elapsed if elapsed else 0.0}
        except Exception as exc:
            return {"prediction": "", "reference": row["Answer"].strip().upper(), "correct": False, "text": "", "error": str(exc), "elapsed_seconds": time.perf_counter() - started}

    runs: dict[str, Any] = {}
    for concurrency in concurrencies:
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            results = list(pool.map(one, selected))
        elapsed = time.perf_counter() - started
        durations = [x["elapsed_seconds"] for x in results]
        successes = [x for x in results if x["error"] is None]
        # 成功率/超时率的分母是全部请求（失败也算），准确率的分母只算拿到评分的请求
        runs[str(concurrency)] = {"concurrency": concurrency, "count": len(results), "results": results, "wall_seconds": elapsed, "requests_per_second": len(results) / elapsed if elapsed else 0.0, "success_rate": len(successes) / len(results) if results else 0.0, "timeout_rate": sum("timed out" in (x["error"] or "").lower() for x in results) / len(results) if results else 0.0, "scored": len(successes), "accuracy": sum(x["correct"] for x in successes) / len(successes) if successes else None, "latency_seconds": {"average": statistics.mean(durations) if durations else 0.0, "p50": percentile(durations, 50), "p95": percentile(durations, 95), "p99": percentile(durations, 99)}}
        print(f"performance_progress=category:{source.stem} concurrency:{concurrency} completed={len(selected)}/{len(selected)}", flush=True)
    baseline = runs["1"]
    tested = runs[str(test_concurrency)]
    def delta(field: str) -> float | None:
        # 准确率在一侧没有可评分样本时是 None，差值同样无从谈起
        if tested[field] is None or baseline[field] is None:
            return None
        return float(tested[field]) - float(baseline[field])
    def ratio(field: str) -> float | None:
        if tested[field] is None or baseline[field] is None:
            return None
        denominator = float(baseline[field])
        return float(tested[field]) / denominator if denominator else None
    report = {
        "dataset": "C-MMLU",
        "category": source.stem,
        "sample_count": len(selected),
        "seed": seed,
        "baseline_concurrency": 1,
        "test_concurrency": test_concurrency,
        "runs": runs,
        "comparison": {
            "accuracy_delta": delta("accuracy"),
            "success_rate_delta": delta("success_rate"),
            "timeout_rate_delta": delta("timeout_rate"),
            "wall_seconds_delta": delta("wall_seconds"),
            "requests_per_second_delta": delta("requests_per_second"),
            "requests_per_second_ratio": ratio("requests_per_second"),
            "average_latency_delta": tested["latency_seconds"]["average"] - baseline["latency_seconds"]["average"],
            "p50_latency_delta": tested["latency_seconds"]["p50"] - baseline["latency_seconds"]["p50"],
            "p95_latency_delta": tested["latency_seconds"]["p95"] - baseline["latency_seconds"]["p95"],
            "p99_latency_delta": tested["latency_seconds"]["p99"] - baseline["latency_seconds"]["p99"],
            "speedup": baseline["wall_seconds"] / tested["wall_seconds"] if tested["wall_seconds"] else None,
        },
    }
    path = output_dir / f"{source.stem}_{len(selected)}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"report={path}", flush=True)
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=str(ROOT / "config/evaluation.yaml")); parser.add_argument("--category"); parser.add_argument("--count", type=int)
    args = parser.parse_args(); evaluate(args.config, args.category, args.count)
