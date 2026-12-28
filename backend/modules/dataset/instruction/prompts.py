"""提示词构造与解析 — 移植自 IntelliData-Forge scripts/auto_pipeline.ts 与
lib/augmentation-pipeline.ts（PipelineExecutor / LLMCritic 批量路径）.

函数清单：
- build_generation_prompt   基础指令生成提示词（域 role + task_template + 认知深度轮询）
- build_repair_prompt       空结果二次纠偏提示词（+ REPAIR_SYSTEM_PROMPT）
- parse_jsonl               三级降级 JSONL 解析（键名归一）
- build_batch_augmentation_prompt  单次调用生成全部策略变体
- parse_batch_augmentation_response
- build_batch_critic_prompt 批量 Critic 质检提示词（域 critic_requirements 注入）
- parse_batch_critic_response / should_accept
- depth_at                  认知深度轮询选取
"""

from __future__ import annotations

import json
import re

# ── 基础指令生成提示词（auto_pipeline.ts L712-730 逐字移植） ─────────────

def build_generation_prompt(
    role: str,
    task_template: str,
    generations_per_chunk: int,
    current_depth: str,
    chunk_text: str,
) -> str:
    task = task_template.replace("${generations_per_chunk}", str(generations_per_chunk))
    return f"""
# 角色设定
{role}

# 核心任务
{task}

# 深度与维度要求 (严格约束)
本次生成的数据必须满足以下特定的认知推理深度：【{current_depth}】。
请严格基于这一维度构造场景。严禁生成原文照抄的简单定义解释题。如果文本分块不支持该深度的场景，请尽最大可能结合你的专业领域知识进行合理延展。

# 文本分块
{chunk_text}

# 输出格式限制
只输出一个严格、完整、可解析的 JSON 数组。数组中的每个对象必须包含且仅包含 instruction、input、output 三个键。
所有分析结论只能写入 output 字段，不得在 JSON 数组之外输出思考过程、推理过程、分析草稿、解释性文字、Markdown、代码块或任何其他内容。
回复的第一个字符必须是 [，最后一个字符必须是 ]。
"""


def depth_at(depth_reqs: list[str], chunk_index: int, rounds_per_chunk: int, r_idx: int) -> str:
    """轮询选取认知深度要求，确保极高多样性（照搬原公式）。"""
    return depth_reqs[(chunk_index * rounds_per_chunk + r_idx) % len(depth_reqs)]


# ── 空结果二次纠偏（auto_pipeline.ts L327-366） ──────────────────────────

REPAIR_SYSTEM_PROMPT = "只输出严格 JSON 数组。不要输出思考过程、推理过程、解释、Markdown 或代码块。"


def build_repair_prompt(
    raw_content: str,
    chunk_text: str,
    current_depth: str,
    generations_per_chunk: int,
) -> str:
    return f"""
上一次模型返回了草稿、思考过程或不可解析内容，没有形成可用数据。请忽略上一次草稿，直接基于下面的【文本分块】生成 {generations_per_chunk} 条数据增强样本。

硬性要求：
1. 只输出 JSON 数组，不要输出任何解释、思考过程、推理过程、分析草稿、Markdown、编号列表或前后缀。
2. JSON 数组中的每个对象只能包含 instruction、input、output 三个字段。
3. instruction 是任务指令，input 是原文事实或业务场景，output 是结构化答案。
4. 不得编造原文没有给出的公司名称、证券代码、规则条款、日期或关键数值；缺失信息应说明"原文未明确披露"。
5. 第一个字符必须是 [，最后一个字符必须是 ]。

本次认知深度要求：
{current_depth}

文本分块：
{chunk_text}

错误返回预览，仅用于判断不要重复这种输出方式：
{raw_content[:800]}
"""


# ── JSONL 解析（auto_pipeline.ts L263-325 三级降级） ─────────────────────

def _normalize_item(obj: object) -> dict | None:
    if not isinstance(obj, dict):
        return None
    instruction = (
        obj.get("instruction") or obj.get("prompt") or obj.get("question")
        or obj.get("指令") or obj.get("问题") or ""
    )
    input_text = (
        obj.get("input") or obj.get("context") or obj.get("source")
        or obj.get("输入") or obj.get("文本") or ""
    )
    output = (
        obj.get("output") or obj.get("answer") or obj.get("response")
        or obj.get("输出") or obj.get("答案") or ""
    )
    if not instruction or not output:
        return None
    return {"instruction": str(instruction), "input": str(input_text), "output": str(output)}


def parse_jsonl(content: str) -> list[dict]:
    """解析模型输出为 Alpaca 样本列表：数组 → 逐行 → 正则提取，逐级降级。"""
    out: list[dict] = []
    if not content:
        return out

    # 剥离 markdown code fence 与解释性包裹
    cleaned = re.sub(r"^```(?:jsonl?|javascript|js)?\s*", "", content.strip(), flags=re.I)
    cleaned = re.sub(r"```\s*$", "", cleaned, flags=re.I).strip()
    fenced = re.search(r"```(?:jsonl?|javascript|js)?\s*([\s\S]*?)```", content, re.I)
    if fenced and fenced.group(1).strip():
        cleaned = fenced.group(1).strip()

    # 第一级：整体 JSON / JSON 数组
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, list):
            for obj in parsed:
                item = _normalize_item(obj)
                if item:
                    out.append(item)
            return out
        item = _normalize_item(parsed)
        if item:
            out.append(item)
        if out:
            return out
    except json.JSONDecodeError:
        pass

    # 第二级：逐行 JSON（剥离列表 bullet 前缀）
    line_prefix = re.compile(r"^[\-\*\d\.\)\s]+")
    for line in cleaned.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = _normalize_item(json.loads(line_prefix.sub("", line)))
            if item:
                out.append(item)
        except json.JSONDecodeError:
            continue

    # 第三级：正则逐个提取 JSON 对象（非贪婪）
    if not out:
        for match in re.finditer(r"\{[\s\S]*?\}", cleaned):
            try:
                item = _normalize_item(json.loads(match.group(0)))
                if item:
                    out.append(item)
            except json.JSONDecodeError:
                continue

    return out


# ── 批量增强（lib/augmentation-pipeline.ts PipelineExecutor） ────────────

_BATCH_STRATEGY_DESCRIPTIONS = {
    "mga": "mga (多体裁多受众角色转换，转换为合规案例、检查报告或通报等体裁，风格发生迁移，但保持法规核心逻辑)",
    "counterfactual": "counterfactual (反事实推理，对原始场景输入/条件做微小改动，使边界测试临界发生偏转，导致输出结论相应变化)",
    "synonym": "synonym (同义替换，对核心法律/金融词汇和业务术语进行同义词替换，保持完全一样的语义)",
    "paraphrase": "paraphrase (句式释义，改变句式、语序重述原始样本，使表达多样化，但保持完全一样的语义)",
    "negation": "negation (否定变换，改变问题为否定性提问或反向询问，并相应调整输出)",
    "entity_replace": "entity_replace (物理实体/名词替换，替换人名、企业名、日期等专有名词，法律合规逻辑不受影响)",
    "question_generation": "question_generation (问题生成/深度追问，基于原始案例提出更深入的二次追问，并给出逻辑严密的解答)",
    "back_translation": "back_translation (双向回译，模拟外语回译风格，使用稍微不同的句法结构和修辞重新叙述，保持原有法律语义)",
    "context_extension": "context_extension (关联上下文/背景扩展，丰富场景前因后果、关联交易背景等，增加信息量和理解难度)",
    "difficulty_scaling": "difficulty_scaling (难度升级，大幅增加该违规场景的复杂程度，增加多重交织违规线索，提高推理层级)",
    "format_transform": "format_transform (格式转换，将输出转换为非三段论格式，例如表格、QA要点清单或合规整改报告等结构化布局)",
}


def build_batch_augmentation_prompt(sample: dict, stages: list[dict]) -> str:
    """单次 API 呼叫生成全部策略变体（照搬原模板，含资本市场约束话术）。"""
    strategy_lines = []
    for idx, stage in enumerate(stages):
        strategy = stage["strategy"]
        desc = _BATCH_STRATEGY_DESCRIPTIONS.get(strategy, f"{strategy} 增强")
        strategy_lines.append(f"{idx + 1}. **{strategy}**: {desc}")
    strategies_desc = "\n".join(strategy_lines)

    return f"""# 顶级 NLP 数据集批量增强任务
你是一个资深大模型训练数据增强专家。我们需要对给定的原始样本进行 {len(stages)} 种不同维度的策略增强，以提高模型微调的多样性、逻辑深度 and 鲁棒性。

## 原始样本
- 指令：{sample.get('instruction', '')}
- 输入：{sample.get('input') or '(无)'}
- 输出：{sample.get('output', '')}

## 待生成的增强策略说明
请基于原始样本，依次生成以下策略对应的全新增强样本。每种策略必须生成且仅生成 1 条：
{strategies_desc}

## 约束要求
1. **严格 JSONL 格式输出**：每一行必须是一个独立的、合法的 JSON 对象，不要包含任何换行符，不要有外部包裹数组。
2. 每个 JSON 对象必须有且仅有四个键：`strategy`（对应的策略英文名称，如 "mga" 等）、`instruction`、`input`、`output`。
3. **内容严谨专业**：所有的输出必须符合中国资本市场监管与合规规范，保持极高学术性和专业度，虚构的案情逻辑自洽。
4. **绝不输出 Markdown 标记**：只输出纯 JSONL 字符串，严禁包含任何 ```json 等 Markdown 包裹符号。

## 输出格式示例
{{"strategy": "mga", "instruction": "...", "input": "...", "output": "..."}}
{{"strategy": "counterfactual", "instruction": "...", "input": "...", "output": "..."}}
"""


def parse_batch_augmentation_response(response: str) -> list[dict] | None:
    """逐行解析 JSONL 变体：{strategy, item:{instruction,input,output}}；单行失败允许其它行提取。"""
    results: list[dict] = []
    for raw_line in response.split("\n"):
        line = raw_line.strip()
        if not line or line.startswith("```"):
            continue
        parsed = None
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", line)
            if match:
                try:
                    parsed = json.loads(match.group(0))
                except json.JSONDecodeError:
                    parsed = None
        if isinstance(parsed, dict) and parsed.get("strategy") and parsed.get("instruction") and parsed.get("output"):
            results.append({
                "strategy": str(parsed["strategy"]),
                "item": {
                    "instruction": str(parsed["instruction"]),
                    "input": str(parsed.get("input") or ""),
                    "output": str(parsed["output"]),
                },
            })
    return results if results else None


# ── 批量 Critic 质检（lib/augmentation-pipeline.ts LLMCritic） ───────────

def build_batch_critic_prompt(
    original: dict,
    variants: list[dict],
    domain_context: str | None = None,
    critic_requirements: list[str] | None = None,
) -> str:
    """批量质检提示词：认知深度约束（原样）+ 域 critic_requirements 专项质检要点注入。"""
    domain_parts: list[str] = []
    if domain_context:
        domain_parts.append(
            "## 领域认知与认知深度约束 (Domain & Cognitive Depth Constraint)\n"
            "特别注意：根据本领域策略，该样本必须表现出以下特定的认知推理深度或业务场景复杂度约束：\n"
            f"【{domain_context}】\n"
            "如果某项增强样本的输出仅仅是简单的概念照抄、事实定义解释，或者没有体现上述约束所要求的"
            "合规场景、边界测试或推理逻辑深度，则在“instruction_following”和“augmentation_effectiveness”"
            "评分维度上最高不超过6.0分，且判定为不达标 (accept: false)。"
        )
    if critic_requirements:
        req_lines = "\n".join(f"- {r}" for r in critic_requirements)
        domain_parts.append(
            "### 领域专项质检要点（逐项核查，任一要点不满足即判不达标）\n" + req_lines
        )
    domain_instruction = ("\n" + "\n\n".join(domain_parts) + "\n") if domain_parts else ""

    strategy_labels = {
        "mga": "MGA风格转换（体裁×受众）", "counterfactual": "反事实推理",
        "synonym": "同义词替换", "paraphrase": "释义改写", "negation": "否定变换",
        "entity_replace": "实体替换", "question_generation": "问题生成",
        "back_translation": "回译", "context_extension": "上下文扩展",
        "difficulty_scaling": "难度调节", "format_transform": "格式转换",
    }
    variants_text = "\n".join(
        f"\n### 增强样本 #{idx + 1}（策略：{strategy_labels.get(v['strategy'], v['strategy'])}）\n"
        f"- 索引ID: {idx}\n"
        f"- 指令：{v['item']['instruction']}\n"
        f"- 输入：{v['item'].get('input') or '(无)'}\n"
        f"- 输出：{v['item']['output']}\n"
        for idx, v in enumerate(variants)
    )

    return f"""# AI训练数据质量评估 - 批量质检模式
{domain_instruction}
## 原始样本
**指令：** {original.get('instruction', '')}
**输入：** {original.get('input') or '(无)'}
**输出：** {original.get('output', '')}

## 待评估增强样本列表
{variants_text}

## 评估维度与标准
请对上述待评估的每一项增强样本进行以下三维度的独立打分评估：
1. 语义忠实度 (semantic_faithfulness): 是否保持了原始样本的核心语义和知识？评分范围 0-10
2. 指令遵循度 (instruction_following): 输出是否正确完整回答了指令？评分范围 0-10
3. 增强有效性 (augmentation_effectiveness): 增强是否带来了有价值的变化（多样性、难度、视角等）？评分范围 0-10
4. 综合评分 (overall_quality): 评分范围 0-10
5. 是否达标 (accept): 根据上述分数综合研判，true 或 false
6. 理由 (reason): 简短说明评估或淘汰理由（1句话）

## 输出格式限制
请严格以 JSON 格式输出，返回一个包含所有待评估样本打分结果的数组，不得有任何 Markdown 代码块包裹或任何解释性文字。
[
  {{
    "index": 0,
    "semantic_faithfulness": 8,
    "instruction_following": 9,
    "augmentation_effectiveness": 7,
    "overall_quality": 8.0,
    "accept": true,
    "reason": "..."
  }},
  ...
]
"""


def _map_critic_item(item: dict, default_index: int = 0) -> dict:
    index = item.get("index")
    return {
        "index": int(index) if index is not None else default_index,
        "semanticFaithfulness": item.get("semantic_faithfulness") or item.get("semanticFaithfulness") or 0,
        "instructionFollowing": item.get("instruction_following") or item.get("instructionFollowing") or 0,
        "augmentationEffectiveness": item.get("augmentation_effectiveness") or item.get("augmentationEffectiveness") or 0,
        "overallQuality": item.get("overall_quality") or item.get("overallQuality") or 0,
        "accepted": item.get("accept") is True or item.get("accepted") is True,
        "reason": item.get("reason") or "",
    }


def parse_batch_critic_response(response: str) -> list[dict] | None:
    """解析批量打分数组；找不到数组时尝试单对象；解析失败返回 None（按未通过处理）。"""
    match = re.search(r"\[[\s\S]*\]", response)
    if not match:
        obj_match = re.search(r"\{[\s\S]*\}", response)
        if obj_match:
            try:
                return [_map_critic_item(json.loads(obj_match.group(0)))]
            except json.JSONDecodeError:
                return None
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    if isinstance(data, list):
        return [_map_critic_item(item) if isinstance(item, dict) else _map_critic_item({}) for item in data]
    return None


def should_accept(scores: dict, thresholds: dict) -> bool:
    """质量门控：四个维度全部达标才通过（augmentation 维原脚本固定 5.0）。"""
    return (
        float(scores.get("semanticFaithfulness", 0)) >= thresholds["semantic"]
        and float(scores.get("instructionFollowing", 0)) >= thresholds["instruction"]
        and float(scores.get("augmentationEffectiveness", 0)) >= thresholds["augmentation"]
        and float(scores.get("overallQuality", 0)) >= thresholds["overall"]
    )
