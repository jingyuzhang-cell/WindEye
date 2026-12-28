/**
 * normalize.ts — 推理响应 → 前端视图模型（契约适配层）
 * ======================================================
 *
 * 为什么必须有这一层
 * ------------------
 * 大项目后端对 `/audit/*` 是**原样透传**（poisoning_routes.py 的 `_forward_raw`），
 * 所以浏览器拿到的就是推理 API（Linux 4090D，multimodal/backend/server.py）
 * 的原始响应。它长这样 ——
 *
 * ① /audit/multimodal（run_audit 信封，明细藏在 raw 里）
 *    {
 *      ok, status: "clean" | "poisoned" | "error",
 *      blocked_modality: "vision" | "audio" | null,
 *      dual, stage1_label, stage2_label, lora_text, base_text,
 *      raw: { status, stage, detected, confidence, audit_result, base_audit,
 *             vision_detail?, audio_detail? }        ← 真正的明细
 *    }
 *
 * ② /audit/vision | /audit/audio（平铺，没有 raw 包裹）
 *    { status: "success", stage: 2, detected, confidence, audit_result,
 *      base_audit?, stage1_label, stage2_label, lora_text, base_text }
 *    被 Stage 1 拦截时只有：{ status: "poisoned", stage: 1, alert }
 *
 * 而视图层（Stage1Card / Stage2Card / ModelCards）需要的是**结构化**的
 * `vision` / `audio` / `multimodal` / `compare` / `base_output`。
 * 中间少了这一层适配，表现就是：**原始响应卡片有数据，其余卡片全是占位符**
 * （Stage1 两行"未参与"、Stage2"未触发跨模态校验"、LoRA 一个"—"、
 *   Base 落到"未开启对比模式"分支）。
 *
 * ⚠️ 上游契约里**没有** `vision` / `audio` / `multimodal` / `threshold` /
 *    `top_label` 这些键 —— 它们是集成时按理想契约定的类型，需要在这里派生。
 *
 * 适配原则
 * --------
 * 1. **不编造数据**：上游没给的概率一律写 `null`（UI 显示"—"），
 *    绝不用 0/1 冒充"置信度"。Stage 1 的检测头只回 argmax，没有概率 ——
 *    想让它显示真实数值，需要推理侧把 `stage1_confidence` 也序列化出来。
 * 2. **保留上游文案**：`stage1_label` / `stage2_label` / `lora_text` /
 *    `base_text` 原样带上，卡片可直接展示推理侧自己的结论。
 * 3. **阈值 0.5 是真的**：Stage 2 判别头是二分类 argmax，
 *    `detected == (p1 >= 0.5)`，所以展示 0.5 与判据严格等价。
 * 4. Stage 1 短路语义要还原：视觉先跑、音频后跑 —— 图像被物理拦截时
 *    音频根本没执行，此时音频行应显示"未参与"而不是"正常"。
 */

import type { AuditResult, Modality, Stage1Detection, Stage2Verdict } from './types';

/** 判别头（二分类 argmax）的等价决策阈值 */
export const DETECT_THRESHOLD = 0.5;

/** 各层模型的可读名（与推理侧 checkpoints 对应，仅用于展示） */
const MODEL_S1_VISION = 'chinese-clip-vit · 图像检测头';
const MODEL_S1_AUDIO = 'resnet18 · 梅尔谱检测头';
const MODEL_S2_VISION = 'Qwen2.5-VL-7B + LoRA';
const MODEL_S2_AUDIO = 'Qwen2-Audio-7B + LoRA';
const MODEL_S2_DUAL = 'Qwen2.5-VL / Qwen2-Audio + LoRA';

type Rec = Record<string, unknown>;

const isRec = (v: unknown): v is Rec =>
  typeof v === 'object' && v !== null && !Array.isArray(v);
const rec = (v: unknown): Rec => (isRec(v) ? v : {});
const str = (v: unknown): string => (typeof v === 'string' ? v : '');
const bool = (v: unknown): boolean | null => (typeof v === 'boolean' ? v : null);
const num = (v: unknown): number | null =>
  typeof v === 'number' && Number.isFinite(v) ? v : null;

/** 端点路径 → 模态 */
const MODALITY_BY_ENDPOINT: Record<string, Modality> = {
  '/audit/multimodal': 'multimodal',
  '/audit/vision': 'vision',
  '/audit/audio': 'audio',
};

export function modalityOfEndpoint(endpoint: string): Modality {
  return MODALITY_BY_ENDPOINT[endpoint] ?? 'multimodal';
}

export interface NormalizeContext {
  /** 本次请求实际走的端点模态（响应里读不到，只能由请求侧告知） */
  modality: Modality;
  /** 用户是否勾选了 Base vs LoRA 对比模式 */
  compare: boolean;
  /** 提交的文本描述 */
  text: string;
}

/**
 * 构造 Stage 1（物理层）结论。
 *
 * 上游只回 argmax，没有概率 —— 因此 confidence / top_score 写 null，
 * UI 会显示"—"，而不是拿 0 或 1 糊弄。
 */
function buildStage1(
  involved: boolean,
  blocked: boolean,
  alert: string,
  model: string,
  which: string,
): Stage1Detection | null {
  if (!involved) return null;

  if (blocked) {
    return {
      status: 'poisoned',
      is_poisoned: true,
      confidence: null,
      threshold: DETECT_THRESHOLD,
      model,
      top_label: alert || `${which}物理攻击`,
      top_label_key: 'physical_attack',
      top_score: null,
      top2_label: '',
      top2_label_key: '',
      top2_score: null,
    };
  }

  return {
    status: 'success',
    is_poisoned: false,
    confidence: null,
    threshold: DETECT_THRESHOLD,
    model,
    top_label: '物理安检通过',
    top_label_key: 'pass',
    top_score: null,
    top2_label: '',
    top2_label_key: '',
    top2_score: null,
  };
}

/**
 * 构造 Stage 2（语义层 / 跨模态）结论。
 *
 * `source` 是承载 `detected` / `confidence` / `audit_result` 的那一层：
 *   双模态 → `raw`（合并结果）或 `raw.vision_detail` / `raw.audio_detail`
 *   单模态 → 响应顶层
 *
 * 上游没有 per-class 的 top1/top2 标签，也没有 threshold 字段 ——
 * 这里只落真实存在的 detected / confidence / audit_result，
 * top_label 留空（Stage2Card 的"头部标签"行会自动隐藏），
 * 模型自己的 【正常】/【毒化】 判决由 reason 全文呈现。
 */
function buildStage2(
  source: Rec,
  model: string,
  crossModal: boolean,
  textQuery: string,
): Stage2Verdict | null {
  const detected = bool(source.detected);
  if (detected === null) return null; // 该层没有跑 / 没有结果

  return {
    status: str(source.status) || 'success',
    is_poisoned: detected,
    confidence: num(source.confidence),
    threshold: DETECT_THRESHOLD,
    model,
    top_label: '',
    top_label_key: '',
    top_score: null,
    top2_label: '',
    top2_label_key: '',
    top2_score: null,
    reason: str(source.audit_result),
    cross_modal: crossModal,
    text_query: textQuery,
  };
}

/**
 * 把任意推理响应归一化成视图层直接可用的 `AuditResult`。
 *
 * 返回对象 = 上游原始字段（展开保留，供"原始响应"卡片展示）
 *          + 派生的结构化字段（vision / audio / multimodal / compare …）。
 */
export function normalizeAuditResult(raw: unknown, ctx: NormalizeContext): AuditResult {
  const top = rec(raw);
  // 双模态端点把明细包在 raw 里；单模态端点是平铺的
  const enveloped = isRec(top.raw);
  const detail = enveloped ? rec(top.raw) : top;

  const status = str(top.status) || str(detail.status) || 'error';
  const stage = num(detail.stage);

  /**
   * 推理层异常：HTTP 200 但 body 是 `{status:"error", message}`，
   * 或 run_audit 的 `{ok:false, ...}` 业务错误信封。
   * 此时两个层都**没跑**，绝不能拿"通过"去填 Stage 1 表格。
   */
  const failed = status === 'error' || bool(top.ok) === false;

  // ── Stage 1：谁在物理层被拦下了？ ──────────────────────────────────
  const declaredBlocked = str(top.blocked_modality);
  const announced = declaredBlocked === 'vision' || declaredBlocked === 'audio';
  const poisonedByStage1 = !failed && status === 'poisoned' && stage === 1;

  let blocked: Modality | null = !failed && announced ? (declaredBlocked as Modality) : null;
  if (!blocked && poisonedByStage1 && ctx.modality !== 'multimodal') {
    // 单模态端点直接透传 run_vision / run_audio，没有 blocked_modality 字段
    blocked = ctx.modality;
  }
  const stage1Blocked = poisonedByStage1 || Boolean(blocked);

  const alert = str(detail.alert);

  // 短路还原：推理顺序是「先视觉、后音频」，谁先命中谁就是终点
  const involvesVision = !failed && ctx.modality !== 'audio';
  const involvesAudio = !failed && ctx.modality !== 'vision';
  let ranVision = involvesVision;
  let ranAudio = involvesAudio;
  if (blocked === 'vision') {
    ranVision = true;
    ranAudio = false; // 音频根本没执行
  } else if (blocked === 'audio') {
    ranVision = involvesVision; // 视觉已跑完且通过
    ranAudio = true;
  }

  const vision = buildStage1(ranVision, blocked === 'vision', alert, MODEL_S1_VISION, '图像');
  const audio = buildStage1(ranAudio, blocked === 'audio', alert, MODEL_S1_AUDIO, '音频');

  // ── Stage 2：语义层（Stage 1 拦截 / 推理异常时不执行） ─────────────
  const stage2Model =
    ctx.modality === 'multimodal'
      ? MODEL_S2_DUAL
      : ctx.modality === 'vision'
        ? MODEL_S2_VISION
        : MODEL_S2_AUDIO;

  const stage2Skipped = stage1Blocked || failed;

  const multimodal = stage2Skipped
    ? null
    : buildStage2(detail, stage2Model, ctx.modality === 'multimodal', ctx.text);

  const visionStage2 = stage2Skipped
    ? null
    : buildStage2(rec(detail.vision_detail), MODEL_S2_VISION, true, ctx.text);
  const audioStage2 = stage2Skipped
    ? null
    : buildStage2(rec(detail.audio_detail), MODEL_S2_AUDIO, true, ctx.text);

  // ── 模型输出 ───────────────────────────────────────────────────────
  const loraOutput = str(detail.audit_result) || str(top.audit_result);
  const baseAudit = str(detail.base_audit) || str(top.base_audit);

  // ── 顶层判决 ───────────────────────────────────────────────────────
  const detected = bool(detail.detected) ?? false;

  return {
    // —— 上游原样字段（原始响应卡片靠它们保持可对照）——
    ...top,
    // —— 派生字段 ——
    status,
    is_poisoned: !failed && (stage1Blocked || detected),
    confidence: failed ? null : num(detail.confidence),
    threshold: DETECT_THRESHOLD,
    modality: ctx.modality,
    dual: bool(top.dual) ?? ctx.modality === 'multimodal',
    blocked_modality: blocked,
    vision,
    audio,
    multimodal,
    vision_stage2: visionStage2,
    audio_stage2: audioStage2,
    compare: ctx.compare,
    /** 已剥掉 "🧠 LoRA 模型: " 前缀的判别正文 */
    reason: loraOutput,
    /** 已剥掉 "🤖 Base 模型: " 前缀的 Base 正文；未跑对比时为空串 */
    base_output: baseAudit,
    text_query: ctx.text,
    model: stage2Model,
    timestamp: new Date().toISOString(),
    error_message: failed
      ? str(detail.message) || str(top.message) || str(top.stage1_label)
      : undefined,
  } as AuditResult;
}
