import type {
  EventSubgraphPayload,
  EventSubgraphResponse,
  ExpandNodePayload,
  ExpandNodeResponse,
  SearchAllPayload,
  SearchAllResponse,
  SubjectTraversePayload,
} from '@/types/knowledgeGraph';

export class KnowledgeGraphApiError extends Error {
  status: number;
  details?: unknown;

  constructor(message: string, status: number, details?: unknown) {
    super(message);
    this.name = 'KnowledgeGraphApiError';
    this.status = status;
    this.details = details;
  }
}

function extractApiErrorMessage(data: any, status: number): string {
  const detail = data?.detail;
  if (typeof detail === 'string') return detail;
  if (detail && typeof detail === 'object') {
    return (
      detail.message ||
      detail.msg ||
      detail.error ||
      detail.code ||
      `知识图谱请求失败（HTTP ${status}）`
    );
  }
  return (
    data?.message ||
    data?.msg ||
    data?.error ||
    `知识图谱请求失败（HTTP ${status}）`
  );
}

async function postJson<T>(
  url: string,
  payload: Record<string, any>,
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json;charset=utf-8' },
      body: JSON.stringify(payload),
    });
  } catch (error) {
    throw new KnowledgeGraphApiError(
      error instanceof Error ? error.message : '知识图谱服务连接失败',
      0,
      error,
    );
  }

  let data: any;
  try {
    data = await response.json();
  } catch (error) {
    throw new KnowledgeGraphApiError(
      `知识图谱接口返回了无法解析的数据（HTTP ${response.status}）`,
      response.status,
      error,
    );
  }

  if (!response.ok || data?.success === false) {
    throw new KnowledgeGraphApiError(
      extractApiErrorMessage(data, response.status),
      response.status,
      data,
    );
  }
  return data as T;
}

export async function searchAllGraph(
  payload: SearchAllPayload,
): Promise<SearchAllResponse> {
  return postJson<SearchAllResponse>('/api/v1/graph/search-all', {
    layer: 'all',
    depth: 2,
    type: 'all',
    relationWhitelist: [],
    layerWhitelist: [],
    includeCrossLayer: true,
    includeProperties: true,
    outputFormat: 'both',
    deduplicate: true,
    responseMode: 'full',
    traversalMode: 'cascade',
    prunePolicy: 'degree_aware',
    maxExpandDegree: 200,
    keepHighDegreeNode: true,
    ...payload,
  });
}

export async function subjectTraverseGraph(
  payload: SubjectTraversePayload,
): Promise<SearchAllResponse> {
  return postJson<SearchAllResponse>('/api/v1/graph/subject-traverse', {
    depth: 3,
    centerLimit: 5,
    relationWhitelist: [],
    layerWhitelist: ['Subject', 'Event', 'Feature', 'Regulation'],
    includeProperties: true,
    ...payload,
  });
}

/**
 * 事件驱动证据子图构建：根据风险事件抽取结果
 * `{event, entities, relations}` 在图谱中融合并构建面向该事件的局部证据子图。
 */
export async function eventSubgraph(
  payload: EventSubgraphPayload,
): Promise<EventSubgraphResponse> {
  return postJson<EventSubgraphResponse>('/api/v1/graph/event-subgraph', {
    depth: 2,
    expansionPolicy: 'evidence_first',
    relationWhitelist: [],
    layerWhitelist: [],
    includeProperties: true,
    prunePolicy: 'evidence_first',
    ...payload,
  });
}

export async function expandGraphNode(
  nodeId: string,
  payload: ExpandNodePayload = {},
): Promise<ExpandNodeResponse> {
  return postJson<ExpandNodeResponse>(
    `/api/v1/graph/expand/${encodeURIComponent(nodeId)}`,
    {
      depth: 2,
      limit: 300,
      relationWhitelist: [],
      layerWhitelist: [],
      includeCrossLayer: true,
      includeProperties: true,
      responseMode: 'full',
      forceExpandHub: false,
      maxFanout: 100,
      prunePolicy: 'degree_aware',
      maxExpandDegree: 200,
      keepHighDegreeNode: true,
      ...payload,
    },
  );
}

// ── Graph quality evaluation (质量评价) ──────────────────────────────

export interface QualityIndicator {
  code: string;
  name: string;
  definition: string;
  formula: string;
  value: string;
  score: number;
  weight: number;
}

export interface QualityDimension {
  code: 'completeness' | 'consistency' | 'accuracy' | 'timeliness';
  name: string;
  description: string;
  weight: number;
  weight_percent: number;
  score: number;
  indicators: QualityIndicator[];
}

export interface QualitySummary {
  total_nodes: number;
  total_relationships: number;
  classified_nodes: number;
  active_layers: number;
  rel_types: number;
  isolated_nodes: number;
  duplicate_groups: number;
  nodes_with_time: number;
  latest_ts: string;
}

export interface QualityEvaluation {
  collected_at: string;
  total_score: number;
  grade: string;
  dimensions: QualityDimension[];
  summary: QualitySummary;
}

export interface QualitySnapshot {
  saved_at: string;
  total_score: number;
  grade: string;
  dimension_scores: Record<string, number>;
  summary?: QualitySummary;
}

export interface QualityHistory {
  items: QualitySnapshot[];
}

export interface QualityReport {
  generated_at: string;
  markdown: string;
  total_score: number;
  grade: string;
}

export interface FeatureKbDomainRow {
  risk_domain: string;
  violation_types: number;
  factor_nodes: number;
  feature_types: number;
  feature_nodes: number;
}

export interface FeatureKbStats {
  domains: FeatureKbDomainRow[];
  totals: Omit<FeatureKbDomainRow, 'risk_domain'>;
  generated_at: string;
}

async function getJson<T>(url: string): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url);
  } catch (error) {
    throw new KnowledgeGraphApiError(
      error instanceof Error ? error.message : '知识图谱服务连接失败',
      0,
      error,
    );
  }
  let data: any;
  try {
    data = await response.json();
  } catch (error) {
    throw new KnowledgeGraphApiError(
      `知识图谱接口返回了无法解析的数据（HTTP ${response.status}）`,
      response.status,
      error,
    );
  }
  if (!response.ok || data?.success === false) {
    throw new KnowledgeGraphApiError(
      extractApiErrorMessage(data, response.status),
      response.status,
      data,
    );
  }
  return (data?.data ?? data) as T;
}

export async function getGraphQualityOverview(
  force = false,
): Promise<QualityEvaluation> {
  return getJson<QualityEvaluation>(
    `/api/v1/graph/quality/overview${force ? '?force=true' : ''}`,
  );
}

export async function getGraphQualityDimensions(
  force = false,
): Promise<Omit<QualityEvaluation, 'summary'>> {
  return getJson<Omit<QualityEvaluation, 'summary'>>(
    `/api/v1/graph/quality/dimensions${force ? '?force=true' : ''}`,
  );
}

export async function getGraphQualityHistory(): Promise<QualityHistory> {
  return getJson<QualityHistory>('/api/v1/graph/quality/history');
}

export async function getFeatureKbStats(): Promise<FeatureKbStats> {
  return getJson<FeatureKbStats>('/api/v1/graph/feature-kb/stats');
}

export async function getGraphQualityReport(
  force = false,
): Promise<QualityReport> {
  return getJson<QualityReport>(
    `/api/v1/graph/quality/report${force ? '?force=true' : ''}`,
  );
}

export async function saveGraphQualitySnapshot(): Promise<QualitySnapshot> {
  let response: Response;
  try {
    response = await fetch('/api/v1/graph/quality/snapshot', {
      method: 'POST',
    });
  } catch (error) {
    throw new KnowledgeGraphApiError(
      error instanceof Error ? error.message : '知识图谱服务连接失败',
      0,
      error,
    );
  }
  let data: any;
  try {
    data = await response.json();
  } catch (error) {
    throw new KnowledgeGraphApiError(
      `知识图谱接口返回了无法解析的数据（HTTP ${response.status}）`,
      response.status,
      error,
    );
  }
  if (!response.ok || data?.success === false) {
    throw new KnowledgeGraphApiError(
      extractApiErrorMessage(data, response.status),
      response.status,
      data,
    );
  }
  return data?.data as QualitySnapshot;
}
