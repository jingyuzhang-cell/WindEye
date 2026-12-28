from __future__ import annotations

import json
from typing import Any


def explainability_prompt(question: str, reference_answer: str, model_answer: str) -> str:
    payload = {
        "question": question,
        "reference_answer": reference_answer,
        "model_answer": model_answer,
    }
    return """你是 GSM8K 数学解题质量评审员。请评审模型回答相对于题目的质量。
只依据给定题目、参考答案和模型回答，不补充外部事实。分别以 1 到 5 分评价：
faithfulness（忠实性：推理是否依据题目、无矛盾和幻觉）、
completeness（完整性：是否覆盖题目所有子任务和关键计算）、
understandability（可理解性：步骤是否清楚易懂）。
只返回 JSON，不要 Markdown：
{"faithfulness":1,"completeness":1,"understandability":1,"overall":1.0,"evidence":"简短依据","issues":[]}

输入：
""" + json.dumps(payload, ensure_ascii=False, indent=2)
