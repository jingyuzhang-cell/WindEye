/**
 * 多模态投毒检测 — API service
 *
 * 全部请求走大项目后端（FastAPI）：
 *   浏览器 ──/api/v1/poisoning/*──▶ 大项目后端 ──HTTP──▶ 推理 API（Linux 4090D）
 *
 * dev 由 umi proxy 转发（config/proxy.ts 的 '/api/' → WINDEYE_API_TARGET，默认 127.0.0.1:8002）。
 * 生产为同域，无需额外配置。
 *
 * 为什么不走 @umijs/max 的 request()：
 *  - request() 默认用 JSON 序列化 body，FormData 会被破坏；这里统一用原生 fetch。
 *  - 但鉴权头必须与 request() 保持一致（Authorization: Bearer <token>），
 *    因此复用项目既有的 getAccessToken / DEV_AUTH_HEADERS。
 */

import { getAccessToken } from '@/auth/tokenStore';

import {
  API_PREFIX,
  AUDIT_TIMEOUT_MS,
  HEALTH_TIMEOUT_MS,
} from './constants';
import { modalityOfEndpoint, normalizeAuditResult } from './normalize';
import { guessMimeSafe } from './utils';
import type {
  ApiEnvelope,
  AuditFormState,
  AuditResult,
  FileSource,
  HealthPayload,
  PresetItem,
} from './types';

/**
 * 开发态绕过鉴权的头。
 *
 * 大项目 backend/api/middleware.py 在 AUTH_ENABLED=false 时全放行；
 * AUTH_MODE=observe 时同样放行但会记录。
 * 若部署环境 AUTH_MODE=enforce，必须有合法 token（走下方 getAccessToken）。
 */
const DEV_AUTH_HEADERS: Record<string, string> = {
  'X-WindEye-Dev-Auth': 'true',
};

/** 组装请求头：开发放行头 + 登录 token（两者并存，后端按 AUTH_MODE 选择） */
function authHeaders(extra?: Record<string, string>): Record<string, string> {
  const headers: Record<string, string> = { ...DEV_AUTH_HEADERS, ...(extra ?? {}) };
  const token = getAccessToken();
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  return headers;
}

/** 从任意错误响应里尽力提取可读文案 */
async function extractError(response: Response): Promise<string> {
  let text = '';
  try {
    text = await response.text();
  } catch {
    return `HTTP ${response.status}`;
  }
  if (!text) return `HTTP ${response.status}`;

  try {
    const body = JSON.parse(text) as {
      detail?: unknown;
      msg?: string;
      message?: string;
      error?: { message?: string };
    };
    if (typeof body.detail === 'string') return body.detail;
    if (body.detail && typeof body.detail === 'object') {
      const d = body.detail as { message?: string };
      if (d.message) return String(d.message);
    }
    if (body.msg) return body.msg;
    if (body.message) return body.message;
    if (body.error?.message) return body.error.message;
  } catch {
    // 非 JSON，直接截断原文
  }
  return text.slice(0, 300);
}

/**
 * 底层请求：统一带超时 + 错误提取 + envelope 解包。
 *
 * @param unwrap 是否把 `{code,msg,success,data}` 拆成 data。
 *               健康检查不拆（需要看到 status:"down" 的完整载荷）。
 */
async function doFetch<T>(
  path: string,
  init: RequestInit,
  timeoutMs: number,
  unwrap: boolean,
): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const response = await fetch(`${API_PREFIX}${path}`, {
      ...init,
      signal: controller.signal,
      headers: authHeaders(init.headers as Record<string, string> | undefined),
    });

    if (!response.ok) {
      throw new Error(await extractError(response));
    }

    const body = (await response.json()) as ApiEnvelope<T> | T;
    if (!unwrap) return body as T;

    const env = body as ApiEnvelope<T>;
    // 有些接口（如预设）后端直接返回裸数组/对象，这里做容错
    if (env && typeof env === 'object' && 'data' in env) {
      return env.data;
    }
    return body as T;
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new Error(`请求超时（${Math.round(timeoutMs / 1000)}s）：推理服务可能仍在计算，请稍后重试`);
    }
    throw err instanceof Error ? err : new Error(String(err));
  } finally {
    clearTimeout(timer);
  }
}

// ═══════════════════════════════════════════════════════════════════════
// 健康检查
// ═══════════════════════════════════════════════════════════════════════

/**
 * GET /api/v1/poisoning/health
 *
 * 永不抛错：上游不可达时后端返回 `status:"down"`。
 * 只有本后端本身不可达（网络/500）才会 reject。
 *
 * ⚠️ 这里**必须 unwrap = true**。后端用 `_api_ok()` 统一包了
 * `{code,msg,success,data}`，而 `HealthPayload` 描述的是 **data 内部**的结构。
 * 早期误传了 `false`（以为是"要拿到完整载荷"），结果拿到的是信封本身 ——
 * 里面根本没有 `upstream` 键，页面在 `health.upstream.reachable`
 * 处抛 `TypeError` 整页崩（`status:"down"` 在 `data` 里，未 unwrap 也照样看得到）。
 */
export async function fetchHealth(): Promise<HealthPayload> {
  return doFetch<HealthPayload>('/health', { method: 'GET' }, HEALTH_TIMEOUT_MS, true);
}

// ═══════════════════════════════════════════════════════════════════════
// 预设
// ═══════════════════════════════════════════════════════════════════════

/**
 * GET /api/v1/poisoning/presets
 *
 * 返回的 imageUrl / audioUrl 已由后端拼成 `/api/v1/poisoning/testdata/...`，
 * 前端可直接 `<img src>` / `fetch()`，由 umi proxy 转发。
 */
export async function fetchPresets(): Promise<PresetItem[]> {
  const data = await doFetch<PresetItem[]>('/presets', { method: 'GET' }, HEALTH_TIMEOUT_MS, true);
  return Array.isArray(data) ? data : [];
}

// ═══════════════════════════════════════════════════════════════════════
// 检测
// ═══════════════════════════════════════════════════════════════════════

/**
 * 按**实际存在的模态**挑选上游端点。
 *
 * 预设里有一半是单模态用例，推理 API 的单模态端点是分开的：
 *   图 + 音 → `/audit/multimodal`（Stage 1 双模态 + Stage 2 跨模态一致性）
 *   仅图    → `/audit/vision`
 *   仅音    → `/audit/audio`
 *
 * 早期版本一律走 multimodal，且要求两个模态都非空 ——
 * 单模态预设因此拿不到文件（见 PresetBar 的空 URL 说明）。
 */
export function auditEndpoint(form: AuditFormState): string {
  if (form.file && form.audio) return '/audit/multimodal';
  if (form.file) return '/audit/vision';
  if (form.audio) return '/audit/audio';
  throw new Error('请至少提供图像或音频');
}

function buildFormData(form: AuditFormState, source: FileSource): FormData {
  const fd = new FormData();
  const { file, audio } = form;
  if (!file && !audio) {
    throw new Error('请至少提供图像或音频');
  }

  // 字段名与推理 API 契约一致：image / audio / text_query / compare / source
  // ⚠️ 只塞入**真正存在**的模态：塞空字段会让上游把空字节交给解码器。
  if (file) {
    fd.append(
      'image',
      file,
      file.name || `image.${guessMimeSafe(file.name, file.type, 'image')}`,
    );
  }
  if (audio) {
    fd.append('audio', audio, audio.name || 'audio.wav');
  }

  fd.append('text_query', form.text ?? '');
  // FastAPI 侧是 bool = Form(False)，FormData 必须传字符串
  fd.append('compare', form.compare ? 'true' : 'false');
  fd.append('source', source);

  return fd;
}

/**
 * POST /api/v1/poisoning/audit/{multimodal | vision | audio}
 *
 * 端点由**实际提供的模态**决定（见 auditEndpoint）：
 *   图 + 音 → multimodal（Stage 1 双模态 + Stage 2 跨模态一致性）
 *   仅图 / 仅音 → vision / audio
 * 大项目后端收到后转发到推理 API 的同名端点。
 *
 * ⚠️ 大项目后端对 /audit/* 是**原样透传**，返回的是推理 API 的原始响应
 *    （只有 stage1_label / detected / raw … 这些键，没有 vision / multimodal）。
 *    因此这里必须过一遍 `normalizeAuditResult()` 才能给视图层用 ——
 *    少了这一步，结果卡片全是占位符，只有"原始响应"有数据。
 */
export async function submitAudit(form: AuditFormState): Promise<AuditResult> {
  const endpoint = auditEndpoint(form);
  const fd = buildFormData(form, 'upload');
  const body = await doFetch<unknown>(endpoint, { method: 'POST', body: fd }, AUDIT_TIMEOUT_MS, true);
  return normalizeAuditResult(body, {
    modality: modalityOfEndpoint(endpoint),
    compare: form.compare,
    text: form.text ?? '',
  });
}

/**
 * POST /api/v1/poisoning/audit/vision —— 仅图像单模态（调试用）
 */
export async function submitVision(
  file: File,
  textQuery: string,
  compare: boolean,
): Promise<AuditResult> {
  const fd = new FormData();
  fd.append('image', file, file.name || 'image.jpg');
  fd.append('text_query', textQuery);
  fd.append('compare', compare ? 'true' : 'false');
  const body = await doFetch<unknown>(
    '/audit/vision',
    { method: 'POST', body: fd },
    AUDIT_TIMEOUT_MS,
    true,
  );
  return normalizeAuditResult(body, { modality: 'vision', compare, text: textQuery });
}

/**
 * POST /api/v1/poisoning/audit/audio —— 仅音频单模态（调试用）
 */
export async function submitAudio(
  file: File,
  textQuery: string,
  compare: boolean,
): Promise<AuditResult> {
  const fd = new FormData();
  fd.append('audio', file, file.name || 'audio.wav');
  fd.append('text_query', textQuery);
  fd.append('compare', compare ? 'true' : 'false');
  const body = await doFetch<unknown>(
    '/audit/audio',
    { method: 'POST', body: fd },
    AUDIT_TIMEOUT_MS,
    true,
  );
  return normalizeAuditResult(body, { modality: 'audio', compare, text: textQuery });
}

/**
 * 测试集文件直连 URL（预设拉取复用）。
 * 走大项目后端转发，避免前端直连内网推理服务。
 */
export function testdataUrl(relPath: string): string {
  const clean = String(relPath).replace(/^\/+/, '');
  return `${API_PREFIX}/testdata/${clean}`;
}
