/**
 * 多领域微调指令集构建 — API service（原生 fetch）
 *
 * - 普通 REST 走相对路径（dev 由 umi proxy 转发到 8002）
 * - SSE 直连后端（umi dev proxy 会缓冲 event-stream），base 取 WINDEYE_SSE_BASE
 * - 开发态附带 X-WindEye-Dev-Auth
 */

import type {
  ChunkPreview,
  DomainsResult,
  FileListResult,
  InstructionDomainKey,
  InstructionSample,
  SampleListResult,
  SelectedFile,
  TaskOverridesPayload,
  TaskStatus,
  UploadResult,
} from './types';

declare const WINDEYE_SSE_BASE: string;

const API_BASE = '/api/v1/instruction';

const DEV_AUTH_HEADERS: Record<string, string> = {
  'X-WindEye-Dev-Auth': 'true',
};

const SSE_BASE: string = typeof WINDEYE_SSE_BASE !== 'undefined' ? WINDEYE_SSE_BASE : '';

/** 从响应中提取错误信息（FastAPI HTTPException detail） */
async function extractError(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body?.detail === 'string') return body.detail;
    return JSON.stringify(body).slice(0, 200);
  } catch {
    return `HTTP ${response.status}`;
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
    throw new Error(await extractError(response));
  }
  return (await response.json()) as T;
}

// ── 域元数据 ──────────────────────────────────────────────────────────

export async function fetchDomains(): Promise<DomainsResult> {
  return request('/domains');
}

// ── 语料（复用 dataset_sources 域目录） ────────────────────────────────

export async function fetchSourceFiles(domain: InstructionDomainKey): Promise<FileListResult> {
  return request(`/sources/${domain}/files`);
}

export async function uploadSources(
  domain: InstructionDomainKey,
  files: File[],
): Promise<UploadResult> {
  const formData = new FormData();
  for (const file of files) {
    formData.append('files', file);
  }
  const response = await fetch(`${API_BASE}/sources/${domain}/upload`, {
    method: 'POST',
    headers: DEV_AUTH_HEADERS,
    body: formData,
  });
  if (!response.ok) {
    throw new Error(await extractError(response));
  }
  return (await response.json()) as UploadResult;
}

// ── 分块预览（不调用 LLM） ────────────────────────────────────────────

export async function previewChunks(
  files: SelectedFile[],
  sampleCount = 3,
): Promise<{ success: boolean; previews: ChunkPreview[] }> {
  return request('/preview/chunk', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      files: files.map((f) => ({ domain: f.domain, relPath: f.relPath })),
      sampleCount,
    }),
  });
}

// ── 流水线任务 ────────────────────────────────────────────────────────

export async function runTask(
  domain: string,
  files: SelectedFile[],
  overrides: TaskOverridesPayload,
): Promise<{ taskId: string; domain: string; fileCount: number; startedAt: string }> {
  return request('/tasks/run-and-execute', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      domain,
      files: files.map((f) => ({ domain: f.domain, relPath: f.relPath })),
      overrides,
    }),
  });
}

/** SSE 事件流地址（直连后端，绕过 dev proxy 缓冲） */
export function sseEventsUrl(taskId: string): string {
  return `${SSE_BASE}${API_BASE}/tasks/${taskId}/events`;
}

export async function cancelTask(taskId: string): Promise<void> {
  await request(`/tasks/${taskId}/cancel`, { method: 'POST' });
}

export async function fetchTaskStatus(taskId: string): Promise<TaskStatus> {
  return request(`/tasks/${taskId}`);
}

// ── 样本库 ────────────────────────────────────────────────────────────

export interface SampleQuery {
  domain?: InstructionDomainKey;
  q?: string;
  type?: string;
  page?: number;
  pageSize?: number;
}

export async function fetchSamples(query: SampleQuery): Promise<SampleListResult> {
  const params = new URLSearchParams();
  if (query.domain) params.set('domain', query.domain);
  if (query.q) params.set('q', query.q);
  if (query.type) params.set('type', query.type);
  if (query.page) params.set('page', String(query.page));
  if (query.pageSize) params.set('pageSize', String(query.pageSize));
  const qs = params.toString();
  return request(`/samples${qs ? `?${qs}` : ''}`);
}

export async function updateSample(
  sampleId: number,
  patch: { instruction?: string; input?: string; output?: string },
): Promise<{ success: boolean; sample: InstructionSample }> {
  return request(`/samples/${sampleId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  });
}

export async function deleteSample(sampleId: number): Promise<void> {
  await request(`/samples/${sampleId}`, { method: 'DELETE' });
}

/** 按域清空样本库（后端要求 confirmed=true） */
export async function clearSamples(domain: InstructionDomainKey): Promise<{ removed: number }> {
  return request(`/samples?domain=${domain}&confirmed=true`, { method: 'DELETE' });
}

export async function importSamples(
  domain: InstructionDomainKey,
  content: string,
  format: 'jsonl' | 'csv',
): Promise<{ success: boolean; inserted: number; skipped: number; invalid: number }> {
  return request(`/samples/import?domain=${domain}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content, format }),
  });
}

/** 导出并触发浏览器下载（需带 dev auth 头，不能用 window.open） */
export async function downloadExport(
  domain: InstructionDomainKey | null,
  fmt: 'jsonl' | 'csv',
): Promise<void> {
  const params = new URLSearchParams({ fmt });
  if (domain) params.set('domain', domain);
  const response = await fetch(`${API_BASE}/samples/export?${params.toString()}`, {
    headers: DEV_AUTH_HEADERS,
  });
  if (!response.ok) {
    throw new Error(await extractError(response));
  }
  const disposition = response.headers.get('Content-Disposition') || '';
  const filename = /filename="([^"]+)"/.exec(disposition)?.[1] ?? `instructions.${fmt}`;
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}
