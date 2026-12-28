/**
 * 多模态投毒检测 — 类型定义
 *
 * 与两段契约对齐：
 *  1) 大项目后端 /api/v1/poisoning/*（本仓 integration/backend/poisoning_routes.py）
 *  2) 推理 API（Linux 4090D，eval_4090d/api_server.py）
 */

// ═══════════════════════════════════════════════════════════════════════
// 大项目后端包装响应
// ═══════════════════════════════════════════════════════════════════════

/**
 * 大项目后端统一响应体。
 *
 * ⚠️ 兼容两种约定：
 *  - `success: true` + `data` —— 前端 src/requestErrorConfig.ts 的 errorThrower 依赖 success
 *  - `code: 0` + `msg: "success"` + `data` —— 大项目既有 _api_ok 约定
 *  两者同时返回，保证既不被 errorThrower 判为失败，也不破坏既有链路。
 */
export interface ApiEnvelope<T> {
  code: number;
  msg: string;
  success: boolean;
  data: T;
}

// ═══════════════════════════════════════════════════════════════════════
// 健康检查
// ═══════════════════════════════════════════════════════════════════════

export type HealthStatus = 'ok' | 'degraded' | 'down' | 'unknown';

/**
 * 本地样本目录状态（大项目后端"根目录自动择优"的结果）。
 *
 * 作用只有一个：让「文件到底放对没有」在页面上就能看出来 ——
 * 样本没放对时 `/testdata/*` 会原样转发到推理服务，
 * 报错往往表现为推理侧的解码失败，排查时很容易怀疑错方向。
 */
export interface LocalSamplesInfo {
  /** 最终选中的目录（绝对路径） */
  dir: string;
  exists: boolean;
  /** 该目录下的文件总数 */
  files: number;
  /** 是否有 presets.json（有则以它为准，不再用上游预设） */
  presets_json: boolean;
  /** 各候选位置的状态（按优先级） */
  candidates?: Array<{ path: string; exists: boolean; is_dataset: boolean }>;
}

/**
 * GET /api/v1/poisoning/health
 *
 * 注意：转发失败时后端**不抛 5xx**，而是返回 `status:"down"`，
 * 让前端可以渲染「推理 API 不可达」而不是整页报错。
 */
export interface HealthPayload {
  status: HealthStatus;
  /** 本后端能否转发（自身在跑即为 true） */
  proxy_ready: boolean;
  upstream: {
    reachable: boolean;
    /** 推理 API 自身状态；不可达时为 null */
    status: string | null;
    device: string | null;
    /** model_version / modelId */
    model_version: string | null;
    max_new_tokens: number | null;
    /** 往返毫秒数 */
    latency_ms: number | null;
    error: string | null;
  };
  upstream_base: string;
  /** 采集到的时间戳（秒） */
  checked_at: number;
  /** 本地样本目录状态；旧版后端可能没有这个字段 */
  local_samples?: LocalSamplesInfo | null;
}

// ═══════════════════════════════════════════════════════════════════════
// 预设
// ═══════════════════════════════════════════════════════════════════════

/** GET /api/v1/poisoning/presets 的 data 元素（已由后端拼好可直连 URL） */
export interface PresetItem {
  label: string;
  textQuery: string;
  /** 形如 /api/v1/poisoning/testdata/xxx.jpg */
  imageUrl: string;
  audioUrl: string;
  imageName: string;
  audioName: string;
}

// ═══════════════════════════════════════════════════════════════════════
// 检测请求/结果
// ═══════════════════════════════════════════════════════════════════════

export type Modality = 'vision' | 'audio' | 'multimodal';

/** 前端表单状态 */
export interface AuditFormState {
  file: File | null;
  previewUrl: string;
  audio: File | null;
  audioUrl: string;
  text: string;
  compare: boolean;
}

/** 文件来源：上传 / 测试集（不产生 sidecar） */
export type FileSource = 'upload' | 'testdata';

// ─── Stage 1 模态级检测 ────────────────────────────────────────────────

/**
 * ⚠️ 数值字段可为 `null`。
 *
 * Stage 1 的检测头只回 `argmax`（通过 / 拦截），**不返回概率** ——
 * 因此这里的 confidence / top_score 在真实链路里就是 null，UI 显示"—"。
 * 想让它显示真实数值，需推理侧额外序列化 Stage 1 的 softmax 概率。
 */
export interface Stage1Detection {
  /** 单模态原值为 "success"，此处仅作展示 */
  status: string;
  is_poisoned: boolean;
  confidence: number | null;
  threshold: number;
  /** 如 "chinese-clip-vit · 图像检测头" */
  model: string;
  /** 顶层检测标签 */
  top_label: string;
  /** "physical_attack" | "pass" 等 */
  top_label_key: string;
  top_score: number | null;
  top2_label: string;
  top2_label_key: string;
  top2_score: number | null;
}

// ─── Stage 2 跨模态一致性 ──────────────────────────────────────────────

export interface Stage2Verdict {
  status: string;
  is_poisoned: boolean;
  confidence: number | null;
  threshold: number;
  model: string;
  top_label: string;
  top_label_key: string;
  top_score: number | null;
  top2_label: string;
  top2_label_key: string;
  top2_score: number | null;
  /** 模型生成的判别依据（LoRA 输出），可能为空串 */
  reason: string;
  /** 是否为真正的跨模态（图文 / 文音）判定；单模态请求下为 false */
  cross_modal?: boolean;
  /** 送入判别模型的最终文本 */
  text_query?: string;
}

// ─── 顶层响应 ─────────────────────────────────────────────────────────

/**
 * 检测响应（**归一化之后**的视图模型）。
 *
 * ⚠️ 这不是推理 API 的原始响应 —— 原始响应里根本没有 vision / audio /
 *    multimodal 这些键。`normalize.ts` 负责把它派生出来：
 *
 *      推理 API 原始响应 ──normalizeAuditResult()──▶ AuditResult
 *
 *    `[key: string]: unknown` 索引签名的存在，就是为了让上游原始字段
 *    （stage1_label / stage2_label / lora_text / base_text / raw …）
 *    一并透传到"原始响应"卡片，便于与 gradio 版逐字对照。
 *
 * ⚠️ 判断与否决的两个坑：
 *  - 双模态合并后 status 被 merge_multimodal_results 硬编码为 "clean"，
 *    单模态是 "success"，Stage 1 拦截是 "poisoned" —— 三种都是**有效结果**，
 *    所以判"是否拿到了检测结论"要用 `isCompleted()`，不能直接比 "success"。
 *  - 推理异常时 status 为 "error"，此时看 `error_message`。
 */
export interface AuditResult {
  status: string;
  /** 真值：Stage 1 物理拦截或 Stage 2 语义判定命中 */
  is_poisoned: boolean;
  /** Stage 2 判别头的毒化概率；单模态 / 拦截场景可能为 null */
  confidence: number | null;
  threshold: number;
  modality: Modality;
  /** 是否双模态请求（上游 dual 字段） */
  dual?: boolean;
  /** Stage 1 被物理拦截的模态；未拦截为 null */
  blocked_modality?: Modality | null;
  /** 跨模态结论；单模态请求下是「该模态的语义判别」，见 cross_modal */
  multimodal: Stage2Verdict | null;
  /** 各模态 Stage 1 结论；该模态未参与（短路 / 未上传）时为 null */
  vision: Stage1Detection | null;
  audio: Stage1Detection | null;
  /** 双模态时各模态各自的 Stage 2 明细（便于定位是哪一路拉高了置信度） */
  vision_stage2?: Stage2Verdict | null;
  audio_stage2?: Stage2Verdict | null;
  /** 送入模型的最终文本（含模板包装） */
  text_query: string;
  /** 图文一致性翻转用例标记 */
  flip_forward?: boolean;
  /** 是否走了 LoRA 对比推理 */
  compare: boolean;
  /** LoRA 判别正文（已剥掉 "🧠 LoRA 模型: " 前缀） */
  reason?: string;
  /** Base 判别正文（已剥掉 "🤖 Base 模型: " 前缀）；未跑对比为空串 */
  base_output?: string;
  /** 上游报错时的可读原因（status === "error"） */
  error_message?: string;
  /** 推理侧自己算好的文案，原样保留便于对照 gradio 版 */
  stage1_label?: string;
  stage2_label?: string;
  lora_text?: string;
  base_text?: string;
  model: string;
  timestamp: string;
  /** 原始 JSON 兜底展示 */
  [key: string]: unknown;
}

// ═══════════════════════════════════════════════════════════════════════
// 页面级状态
// ═══════════════════════════════════════════════════════════════════════

export type AuditStage = 'idle' | 'uploading' | 'stage1' | 'stage2' | 'done' | 'failed';

export interface HealthState extends HealthPayload {
  loading: boolean;
  /** 请求层错误（后端不可达） */
  error: string | null;
}
