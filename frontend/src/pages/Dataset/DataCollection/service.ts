/**
 * 多领域数据采集 — API service（原生 fetch）
 *
 * - 普通 REST 请求走相对路径（dev 由 umi proxy 转发到 8002）
 * - SSE 直连后端（umi dev proxy 会缓冲 event-stream），
 *   base 取构建期注入的 WINDEYE_SSE_BASE（dev=http://localhost:8002，生产同域）
 * - 开发态附带 X-WindEye-Dev-Auth（AUTH_ENABLED=false 时后端放行）
 */

import type {
  DatasetCrawlConfig,
  DatasetDomainKey,
  DomainInfo,
  FileListResult,
  InvestSourceOption,
  RiskEventSourceOption,
  UploadResult,
} from './types';

declare const WINDEYE_SSE_BASE: string;

const API_BASE = '/api/v1/dataset';

const DEV_AUTH_HEADERS: Record<string, string> = {
  'X-WindEye-Dev-Auth': 'true',
};

const SSE_BASE: string =
  typeof WINDEYE_SSE_BASE !== 'undefined' ? WINDEYE_SSE_BASE : '';

/** 从响应中提取错误信息（FastAPI HTTPException detail 可能是字符串或对象） */
async function extractError(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body?.detail === 'string') return body.detail;
    if (body?.detail?.message) {
      const rejected = Array.isArray(body.detail.rejected)
        ? body.detail.rejected
            .map(
              (r: { name: string; reason: string }) => `${r.name}: ${r.reason}`,
            )
            .join('；')
        : '';
      return rejected
        ? `${body.detail.message} — ${rejected}`
        : String(body.detail.message);
    }
    return JSON.stringify(body).slice(0, 200);
  } catch {
    return `HTTP ${response.status}`;
  }
}

/** 带 HTTP 状态码的业务错误（用于区分 409 同域互斥等可识别情形）。 */
export class ApiError extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      ...DEV_AUTH_HEADERS,
      ...(init.headers as Record<string, string> | undefined),
    },
  });
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status);
  }
  return (await response.json()) as T;
}

// ── 域元数据 ──────────────────────────────────────────────────────────

export async function fetchDomains(): Promise<{
  domains: DomainInfo[];
  investSources: InvestSourceOption[];
  riskEventSources: RiskEventSourceOption[];
  root: string;
}> {
  return request('/domains');
}

// ── 爬虫采集 ─────────────────────────────────────────────────────────

interface RunResponse {
  taskId: string;
  domain: string;
  sources: string[];
  startedAt: string;
}

export async function runCrawl(
  domain: DatasetDomainKey,
  config: DatasetCrawlConfig,
): Promise<RunResponse> {
  return request<RunResponse>(`/${domain}/crawl/run-and-execute`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      keywords: config.keywords,
      date_start: config.dateStart || undefined,
      date_end: config.dateEnd || undefined,
      company_keywords: config.companyKeywords,
      company_match_scope: config.companyMatchScope,
      max_pages: config.maxPages,
      max_depth: config.maxDepth,
      sources: config.sources,
      headless: config.headless,
    }),
  });
}

/** SSE 事件流地址（直连后端，绕过 dev proxy 缓冲） */
export function sseEventsUrl(taskId: string): string {
  return `${SSE_BASE}${API_BASE}/tasks/${taskId}/events`;
}

export async function cancelCrawl(taskId: string): Promise<void> {
  await request(`/tasks/${taskId}/cancel`, { method: 'POST' });
}

export async function fetchTaskStatus(taskId: string): Promise<{
  taskId: string;
  domain: string;
  status: string;
  results: Record<string, unknown>;
}> {
  return request(`/tasks/${taskId}`);
}

// ── 手动导入 ─────────────────────────────────────────────────────────

export async function uploadFiles(
  domain: DatasetDomainKey,
  files: File[],
): Promise<UploadResult> {
  const formData = new FormData();
  for (const file of files) {
    formData.append('files', file);
  }
  const response = await fetch(`${API_BASE}/${domain}/uploads`, {
    method: 'POST',
    headers: DEV_AUTH_HEADERS,
    body: formData,
  });
  if (!response.ok) {
    throw new Error(await extractError(response));
  }
  return (await response.json()) as UploadResult;
}

// ── 源文件管理 ────────────────────────────────────────────────────────

export async function fetchDomainFiles(
  domain: DatasetDomainKey,
): Promise<FileListResult> {
  return request(`/${domain}/files`);
}

export async function deleteDomainFile(
  domain: DatasetDomainKey,
  relPath: string,
): Promise<void> {
  await request(
    `/${domain}/files?confirmed=true&relPath=${encodeURIComponent(relPath)}`,
    {
      method: 'DELETE',
    },
  );
}

export async function clearDomainFiles(
  domain: DatasetDomainKey,
): Promise<void> {
  await request(`/${domain}/files?confirmed=true`, { method: 'DELETE' });
}
