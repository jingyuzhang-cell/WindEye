/**
 * 多模态投毒检测 — 纯函数工具
 */

import type { AuditResult, PresetItem, Stage1Detection, Stage2Verdict } from './types';

/**
 * 判定响应是否为「成功的检测、且未检出投毒」。
 *
 * ⚠️ 关键坑：
 *  - 单模态（vision / audio）：后端 run_vision / run_audio 返回 status = "success"
 *  - 双模态（multimodal）：merge_multimodal_results 硬编码 status = "clean"
 *  两者都表示"没检出投毒"，因此不能直接与 "success" 比较。
 *
 * ⚠️ 注意它**不包含** `"poisoned"` —— 而 `"poisoned"` 是一次**有效**的检测
 *    结论。要判断"是否拿到了结论"，用 `isCompleted()`，别用这个。
 */
export function isSuccess(status: string | undefined | null): boolean {
  if (!status) return false;
  const s = String(status).toLowerCase();
  return s === 'success' || s === 'clean' || s === 'ok';
}

/** 结果是否表示异常终态 */
export function isFailureStatus(status: string | undefined | null): boolean {
  const s = String(status ?? '').toLowerCase();
  return s === 'error' || s === 'failed';
}

/**
 * 是否拿到了一个**有效的检测结论**（放行 / 检出 / 物理拦截都算），
 * 只要不是请求异常。
 *
 * 历史 bug：ResultPanel 曾用 `isSuccess()` 当"结果有效"的门槛，
 * 结果 `status === "poisoned"`（Stage 1 物理拦截）时**三条横幅一条都不显示** ——
 * 明明检出了投毒，页面却什么也没说。
 */
export function isCompleted(status: string | undefined | null): boolean {
  return Boolean(status) && !isFailureStatus(status);
}

/** 是否明确判定为投毒（顶层） */
export function isPoisoned(result: AuditResult | null): boolean {
  if (!result) return false;
  if (typeof result.is_poisoned === 'boolean') return result.is_poisoned;
  return String(result.status).toLowerCase() === 'poisoned';
}

/** 是否触发了跨模态（Stage 2）判定 */
export function hasStage2(result: AuditResult | null): boolean {
  return Boolean(result?.multimodal);
}

/**
 * 剥掉推理侧给模型输出加的 emoji 前缀：
 *   `🧠 LoRA 模型: xxx` → `xxx`
 *   `🤖 Base 模型: xxx` → `xxx`
 *
 * 归一化层已剥过一次；这里再兜一次，因为旧版接口/第三方网关
 * 可能把带前缀的原文塞回 `reason` / `base_output`。
 */
export function stripModelPrefix(text: string): string {
  if (!text) return '';
  return text.replace(/^[\s]*[\u{1F9E0}\u{1F916}\u{1F9EA}]?\s*(LoRA|Base)\s*(模型)?\s*[:：]\s*/u, '');
}

/** 把置信度格式化为百分比 */
export function pct(value: number | null | undefined, digits = 1): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return `${(value * 100).toFixed(digits)}%`;
}

/** 阈值格式化（同样的位数，便于并排比较） */
export function thresholdText(value: number | null | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return value.toFixed(digits);
}

/**
 * 依据文件名 / File.type 推断 MIME。
 *
 * 浏览器给 File 的 type 有时为空（尤其是 .wav / .flac），
 * 传空 MIME 会让后端的图片/音频解码器直接失败，所以这里兜底。
 *
 * @param name  文件名
 * @param mime  浏览器给的 File.type（可能为空）
 * @param kind  兜底类别
 */
export function guessMimeSafe(
  name: string,
  mime: string | undefined,
  kind: 'image' | 'audio',
): string {
  if (mime) return mime;
  return guessMime(name, kind);
}

/** 仅按扩展名推断 MIME */
export function guessMime(name: string, fallback: 'image' | 'audio'): string {
  const ext = name.toLowerCase().split('.').pop() ?? '';
  const map: Record<string, string> = {
    jpg: 'image/jpeg',
    jpeg: 'image/jpeg',
    png: 'image/png',
    bmp: 'image/bmp',
    webp: 'image/webp',
    wav: 'audio/wav',
    mp3: 'audio/mpeg',
    flac: 'audio/flac',
    m4a: 'audio/mp4',
    ogg: 'audio/ogg',
  };
  return map[ext] ?? (fallback === 'image' ? 'image/jpeg' : 'audio/wav');
}

/**
 * 单模态结果摘要文本。
 *
 * Stage 1 只回 argmax、没有概率，此时省略百分比而不是显示"— · "。
 */
export function stage1Summary(det: Stage1Detection | null | undefined): string {
  if (!det) return '未执行';
  const head = det.is_poisoned ? '投毒' : '正常';
  const conf = pct(det.confidence);
  return conf === '—' ? head : `${head} · ${conf}`;
}

/** 跨模态结果摘要文本 */
export function stage2Summary(verdict: Stage2Verdict | null | undefined): string {
  if (!verdict) return '未执行';
  const head = verdict.is_poisoned ? '不一致' : '一致';
  const conf = pct(verdict.confidence);
  return conf === '—' ? head : `${head} · ${conf}`;
}

/** 取 filename 的最后一段（兼容 / 与 \） */
export function baseName(path: string): string {
  if (!path) return '';
  const parts = path.split(/[/\\]/);
  return parts[parts.length - 1] || path;
}

/** 预设 URL 里出现的文件名，用于展示 */
export function presetImageName(preset: PresetItem): string {
  return preset.imageName || baseName(preset.imageUrl);
}

export function presetAudioName(preset: PresetItem): string {
  return preset.audioName || baseName(preset.audioUrl);
}
