/** 一键分析运行 API + SSE 封装（Phase 6）。 */

export interface RunState {
  runId: string;
  analysisId: string;
  status: 'running' | 'completed' | 'failed';
  currentStage: string;
  startedAt?: string;
  finishedAt?: string;
  error?: string | null;
}

export interface RunEvent {
  event: string;
  runId?: string;
  analysisId?: string;
  stage?: string;
  status?: string;
  fromCache?: boolean;
  durationMs?: number;
  timestamp?: string;
  [key: string]: unknown;
}

export interface RunEventHandlers {
  onEvent: (event: RunEvent, lastEventId: string) => void;
  onError?: () => void;
}

/** SSE 服务基址（define 注入）：dev 直连后端避免代理缓冲，生产同域 */
declare const WINDEYE_SSE_BASE: string | undefined;
const SSE_BASE: string = typeof WINDEYE_SSE_BASE === 'string' && WINDEYE_SSE_BASE
  ? WINDEYE_SSE_BASE.replace(/\/+$/, '')
  : '';

/** 启动一键分析（立即返回 runId，进度经 SSE 推送） */
export async function startAnalysisRun(
  analysisId: string,
  payload: { seedNames: string[]; seedIds: string[]; force: boolean },
): Promise<RunState> {
  const res = await fetch(`/api/v1/governance/analyses/${analysisId}/run`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || !data.success) {
    throw new Error(data.detail || data.message || `启动分析失败（HTTP ${res.status}）`);
  }
  return data.data as RunState;
}

/** 查询分析最终状态（GET analysis = 最终真相） */
export async function fetchAnalysis(analysisId: string): Promise<any> {
  const res = await fetch(`/api/v1/governance/analyses/${analysisId}`);
  const data = await res.json().catch(() => ({}));
  if (!res.ok || !data.success) return null;
  return data.data;
}

/** 查询一键分析产物（子图/群体/传导/报告），供面板回填 */
export async function fetchAnalysisResults(analysisId: string): Promise<any | null> {
  const res = await fetch(`/api/v1/governance/analyses/${analysisId}/results`);
  const data = await res.json().catch(() => ({}));
  if (!res.ok || !data.success) return null;
  return data.data;
}

/** SSE 已知事件名（EventSource 自定义事件需逐个注册） */
export const RUN_EVENT_NAMES = [
  'analysis.started',
  'subgraph.started',
  'subgraph.cache_hit',
  'subgraph.completed',
  'community.started',
  'community.cache_hit',
  'community.completed',
  'transmission.started',
  'transmission.cache_hit',
  'transmission.completed',
  'blacklist.started',
  'blacklist.completed',
  'report.started',
  'report.completed',
  'analysis.completed',
  'analysis.failed',
] as const;

/**
 * 订阅分析运行事件（原生 EventSource，走 8001 代理相对路径）。
 * 返回取消函数；组件卸载时必须调用，避免多个 EventSource 并存。
 * 去重：后端事件带 `id:`（序号），EventSource 提供 lastEventId，序号不回退。
 */
export function subscribeAnalysisRun(
  analysisId: string,
  runId: string,
  handlers: RunEventHandlers,
): () => void {
  const es = new EventSource(
    `${SSE_BASE}/api/v1/governance/analyses/${encodeURIComponent(analysisId)}/events?runId=${encodeURIComponent(runId)}`,
  );
  let lastEventId = '';
  let closed = false;

  const dispatch = (eventId: string, raw: string) => {
    // 事件序号去重（历史回放与实时切换边界 / 浏览器自动重连）
    if (eventId && lastEventId && eventId <= lastEventId) return;
    if (eventId) lastEventId = eventId;
    try {
      handlers.onEvent(JSON.parse(raw) as RunEvent, eventId);
    } catch {
      // 忽略坏数据
    }
  };

  for (const name of RUN_EVENT_NAMES) {
    es.addEventListener(name, (evt) => {
      dispatch((evt as MessageEvent).lastEventId || '', (evt as MessageEvent).data);
    });
  }
  es.onerror = () => {
    // EventSource 会自动重连；这里仅通知（不强制关闭）
    handlers.onError?.();
  };

  return () => {
    closed = true;
    es.close();
  };
}
