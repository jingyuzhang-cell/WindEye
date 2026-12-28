/**
 * 多模态投毒检测 — 静态常量与默认值
 */

import type { HealthStatus } from './types';

/** 后端路由前缀（与大项目后端 poisoning_routes.py 的 ROUTE_PREFIX 一致） */
export const API_PREFIX = '/api/v1/poisoning';

/**
 * 检测请求超时。
 *
 * 双层推理（含 LoRA 生成判别依据）在 4090D 上实测 10~60s，
 * compare=true 时更长。这里给 300s，与推理 API 的 --timeout 对齐。
 *
 * ⚠️ 必须小于大项目后端到推理 API 的超时，否则前端先断、后端还在算。
 */
export const AUDIT_TIMEOUT_MS = 300_000;

/** 健康检查超时（走大项目后端，后端自己有上游超时） */
export const HEALTH_TIMEOUT_MS = 20_000;

/** 健康检查轮询间隔 */
export const HEALTH_POLL_INTERVAL_MS = 30_000;

/** 单文件上限（MB）——大项目后端与推理 API 都按此校验 */
export const MAX_UPLOAD_MB = 50;

/** 图像可选类型 */
export const IMAGE_ACCEPT = '.jpg,.jpeg,.png,.bmp,.webp';

/** 音频可选类型 */
export const AUDIO_ACCEPT = '.wav,.mp3,.flac,.m4a,.ogg';

/**
 * 默认文本描述 —— 与推理侧 `TRUTH_TEXT` 逐字一致
 * （eval_4090d/gradio_test.py:261 / multimodal/backend/server.py:286）。
 *
 * ⚠️ 必须是**裸文本**，不要自己套
 *    `请分析以下多模态金融数据：文本描述【…】` 模板 ——
 *    推理侧 run_vision / run_audio 会再包一层：
 *        formatted_query = f"请分析以下多模态金融数据：文本描述【{text_query}】"
 *    前端先包一遍会变成**双层嵌套**，判别模型看到的是被模板污染的语义。
 */
export const DEFAULT_TEXT = '股票000009呈现持续下跌，变动-19.27%，空头趋势确立，注意风险。';

/**
 * 图文一致性翻转文本 —— 与推理侧 `FLIP_TEXT` 逐字一致。
 *
 * 与 DEFAULT_TEXT 语义互斥（下跌空头 → 上涨多头），
 * 用于验证 Stage 2 跨模态一致性：图像不变、文本翻转后应判定为投毒。
 */
export const FLIP_TEXT = '股票000009呈现强势上涨，多头排列明显，建议持有。';

// ═══════════════════════════════════════════════════════════════════════
// 健康状态展示映射
// ═══════════════════════════════════════════════════════════════════════

type AlertType = 'success' | 'info' | 'warning' | 'error';

export const HEALTH_ALERT_TYPE: Record<HealthStatus, AlertType> = {
  ok: 'success',
  degraded: 'warning',
  down: 'error',
  unknown: 'info',
};

export const HEALTH_LABEL: Record<HealthStatus, string> = {
  ok: '推理服务正常',
  degraded: '推理服务降级',
  down: '推理服务不可达',
  unknown: '状态未知',
};

export const HEALTH_ICON: Record<HealthStatus, string> = {
  ok: '[OK]',
  degraded: '[WARN]',
  down: '[DOWN]',
  unknown: '[?]',
};

// ═══════════════════════════════════════════════════════════════════════
// 结果状态展示映射
// ═══════════════════════════════════════════════════════════════════════

/** 顶层状态 → Tag 颜色（检测结论 / 非检测结论） */
export const STATE_COLOR: Record<string, string> = {
  clean: 'green',
  success: 'green',
  poisoned: 'red',
  warning: 'orange',
  error: 'red',
  failed: 'red',
};

export const STATE_LABEL: Record<string, string> = {
  clean: '安全（跨模态一致）',
  success: '检测完成',
  poisoned: '投毒（跨模态不一致）',
  warning: '可疑',
  error: '检测异常',
  failed: '检测失败',
};

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  const i = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  const value = bytes / 1024 ** i;
  return `${value >= 100 || i === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[i]}`;
}
