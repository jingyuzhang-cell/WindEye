from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from .target_client import TargetClient, TargetConfig

ROOT = Path(__file__).resolve().parents[1]


def load_config(path: str | Path) -> dict[str, Any]:
    with Path(path).open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def final_number(text: str) -> str:
    value = text.rsplit("####", 1)[-1]
    nums = re.findall(r"[-+]?\d+(?:\.\d+)?", value.replace(",", ""))
    return nums[-1] if nums else ""


def normal_number(value: Any) -> float | int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)) and float(value).is_integer():
        return int(value)
    return float(value)


def numbers_equal(a: Any, b: Any) -> bool:
    try:
        return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-9)
    except (TypeError, ValueError):
        return str(a).strip() == str(b).strip()


def safe_eval(expression: str, values: dict[str, Any]) -> Any:
    tree = ast.parse(expression, mode="eval")
    allowed = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.USub, ast.UAdd, ast.Constant, ast.Name, ast.Call, ast.Load, ast.Compare, ast.Gt, ast.GtE, ast.Lt, ast.LtE, ast.Eq, ast.NotEq, ast.BoolOp, ast.And, ast.Or)
    if any(not isinstance(node, allowed) for node in ast.walk(tree)):
        raise ValueError("unsupported expression")
    funcs = {"round": round, "abs": abs, "min": min, "max": max}
    return eval(compile(tree, "<dynamic>", "eval"), {"__builtins__": {}, **funcs}, values)


def sample_values(item: dict[str, Any], rng: random.Random) -> dict[str, Any]:
    variables = item["variables"]
    for _ in range(2000):
        values = {}
        for spec in variables:
            lo, hi = spec["range"]
            kind = spec.get("type", "number")
            if kind in ("integer", "even_integer"):
                values[spec["name"]] = rng.randint(int(lo), int(hi))
                if kind == "even_integer" and values[spec["name"]] % 2:
                    values[spec["name"]] += 1 if values[spec["name"]] < int(hi) else -1
            else:
                values[spec["name"]] = rng.choice([lo, hi]) if lo != hi else lo
        try:
            if all(bool(safe_eval(c, values)) for c in item.get("constraints", [])):
                answer = safe_eval(item["answer_expression"], values)
                if math.isfinite(float(answer)) and float(answer) >= 0:
                    return values
        except Exception:
            continue
    raise RuntimeError(f"could not sample {item['template_id']}")


def config_fingerprint(config: dict[str, Any], templates: list[dict[str, Any]]) -> str:
    payload = {"target": config["target_model"], "seed": config.get("seed"), "dynamic": config["dynamic"], "ids": [x["template_id"] for x in templates]}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def run(config_path: str | Path) -> Path:
    config = load_config(config_path)
    dynamic = config["dynamic"]
    templates_path = (ROOT / dynamic["templates_path"]).resolve()
    templates = read_jsonl(templates_path)
    # Dynamic sample_count means the number of templates to draw.
    template_count = dynamic.get("sample_count", dynamic.get("template_count"))
    shared_seed = int(config.get("seed", 0))
    if template_count is not None:
        template_count = min(max(0, int(template_count)), len(templates))
        if template_count < len(templates):
            # Select a reproducible subset while leaving the value-sampling RNG
            # independent, so changing the subset does not alter its samples.
            select_rng = random.Random(shared_seed)
            templates = select_rng.sample(templates, template_count)
    variants = int(dynamic.get("variants_per_template", 5))
    output = (ROOT / dynamic.get("output_dir", "reports/gsm8k_dynamic")).resolve()
    output.mkdir(parents=True, exist_ok=True)
    progress = output / "progress.jsonl"
    meta = output / "progress.meta.json"
    fingerprint = config_fingerprint(config, templates)
    old: dict[str, dict[str, Any]] = {}
    if meta.exists() and progress.exists():
        try:
            if json.loads(meta.read_text(encoding="utf-8")).get("fingerprint") == fingerprint:
                old = {x["case_id"]: x for x in read_jsonl(progress)}
        except Exception:
            old = {}
    meta.write_text(json.dumps({"fingerprint": fingerprint, "updated_at": datetime.now(timezone.utc).isoformat()}, ensure_ascii=False, indent=2), encoding="utf-8")
    target_raw = dict(config["target_model"])
    target_raw.setdefault("seed", config.get("seed"))
    target = TargetConfig(**{k: target_raw[k] for k in TargetConfig.__dataclass_fields__ if k in target_raw})
    client = TargetClient(target, float(config.get("timeouts", {}).get("request_seconds", 120)))
    rng = random.Random(shared_seed)
    cases = []
    for item in templates:
        baseline_id = item["template_id"] + ":baseline"
        if baseline_id not in old:
            cases.append({"case_id": baseline_id, "template_id": item["template_id"], "kind": "baseline", "question": item["original_question"], "reference_answer": final_number(item["original_answer"]), "sampled_parameters": None})
        for variant in range(variants):
            case_id = f"{item['template_id']}:variant:{variant}"
            if case_id in old:
                continue
            values = sample_values(item, rng)
            answer = safe_eval(item["answer_expression"], values)
            cases.append({"case_id": case_id, "template_id": item["template_id"], "kind": "variant", "variant": variant, "question": item["template_text"].format(**values), "reference_answer": normal_number(answer), "sampled_parameters": values})
    progress_every = max(1, int(dynamic.get("progress_every", 10)))
    concurrency = max(1, int(dynamic.get("concurrency", 2)))
    progress_file = progress.open("a", encoding="utf-8")

    def one(case: dict[str, Any]) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            response = client.answer(case["question"])
            text = response["text"]
            parsed = final_number(text)
            correct = numbers_equal(parsed, case["reference_answer"])
            return {**case, "model_text": text, "parsed_answer": parsed, "correct": correct, "error": None, "elapsed_seconds": time.perf_counter() - started, "completed_at": datetime.now(timezone.utc).isoformat()}
        except Exception as exc:
            return {**case, "model_text": "", "parsed_answer": "", "correct": False, "error": str(exc), "elapsed_seconds": time.perf_counter() - started, "completed_at": datetime.now(timezone.utc).isoformat()}

    print(f"dynamic_resume completed={len(old)} pending={len(cases)} total={len(templates) * (variants + 1)}", flush=True)
    results = list(old.values())
    try:
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            for i, result in enumerate(pool.map(one, cases), 1):
                results.append(result)
                progress_file.write(json.dumps(result, ensure_ascii=False) + "\n"); progress_file.flush()
                if i % progress_every == 0 or i == len(cases):
                    print(f"dynamic_progress={len(results)}/{len(templates) * (variants + 1)}", flush=True)
    finally:
        progress_file.close()
    by_id = {x["case_id"]: x for x in results}
    ordered = [by_id[k] for k in sorted(by_id)]
    final_path = output / "results.json"
    baseline = [x for x in ordered if x["kind"] == "baseline"]
    variants_rows = [x for x in ordered if x["kind"] == "variant"]
    per_template = []
    for item in templates:
        b = next(x for x in baseline if x["template_id"] == item["template_id"])
        vv = [x for x in variants_rows if x["template_id"] == item["template_id"]]
        vs = [x for x in vv if x["error"] is None]
        per_template.append({"template_id": item["template_id"], "baseline_correct": b["correct"], "baseline_answer": b["reference_answer"], "variant_accuracy": sum(x["correct"] for x in vs) / len(vs) if vs else None, "variant_scored": len(vs), "all_variants_correct": all(x["correct"] for x in vs) if vs else None, "variants": vv})
    # 请求失败的样本不进分母：分母只算真正拿到评分的样本，一个不剩时记 None（前端显示 —）
    baseline_scored = [x for x in baseline if x["error"] is None]
    variant_scored = [x for x in variants_rows if x["error"] is None]
    summary = {"template_count": len(templates), "variants_per_template": variants, "baseline_accuracy": sum(x["correct"] for x in baseline_scored) / len(baseline_scored) if baseline_scored else None, "variant_accuracy": sum(x["correct"] for x in variant_scored) / len(variant_scored) if variant_scored else None, "baseline_correct": sum(x["correct"] for x in baseline_scored), "variant_correct": sum(x["correct"] for x in variant_scored), "baseline_scored": len(baseline_scored), "variant_scored": len(variant_scored), "total_requests": len(ordered), "request_errors": sum(x["error"] is not None for x in ordered), "per_template": per_template}
    final_path.write_text(json.dumps({"summary": summary, "cases": ordered}, ensure_ascii=False, indent=2), encoding="utf-8")
    return final_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(); parser.add_argument("--config", default=str(ROOT / "config/evaluation.yaml")); args = parser.parse_args(); print(f"report={run(args.config)}")
