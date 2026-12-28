/**
 * 算法评测（/api/v1/eval-llm）前端服务。
 * - GET  /dims → { success, data: { <eval_type>: EvalTypeMeta } }
 * - GET  /datasets → { success, data: DatasetInfo[] }
 * - POST /run  → { success, task_id, eval_type, status }（无 data 包装）
 * - GET  /tasks/{id} → { success, data: LLMTaskDetail }
 * - POST /tasks/{id}/cancel → { success, data }
 * - GET  /tasks → { success, data: LLMTaskSummary[] }
 */
import { request } from '@umijs/max';


export type LLMEvalType = 'jailbreak' | 'dynamic' | 'performance' | 'fairness' | 'explainability';
export type LLMTaskStatus = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';

export interface ParamSchema {
  type?: string | string[];
  items?: { type?: string };
  default?: unknown;
  description?: string;
}

/** 每个评测类型对应的服务端预置题集说明 */
export interface EvalDatasetMeta {
  name: string;
  kind: 'fixed' | 'fixed_pairs' | 'pick_category' | 'pick_categories';
}

export interface EvalTypeMeta {
  label: string;
  description: string;
  dataset: EvalDatasetMeta;
  params_schema: Record<string, ParamSchema>;
}

/**
 * 待测模型端点（透传给 eval_proj 引擎的 target_model）。页面只暴露接口地址 /
 * 模型名 / 可选 API Key；temperature / max_tokens / enable_thinking 用服务端
 * evaluation.yaml 预置默认，。
 */
export interface TargetModelParams {
  base_url?: string;
  model?: string;
  api_key?: string;
}

/** 任务进度 */
export interface LLMEvalProgress {
  stage: string;
  done: number;
  total: number;
  detail?: string;
}

/** GET /datasets 返回的每个题集清单项 */
export interface DatasetInfo {
  eval_type: LLMEvalType;
  name: string;
  kind: string;
  available: boolean;
  templates?: number;
  rows?: number;
  categories?: string[];
  pairs?: number;
  cases?: number;
  strategies?: string[];
  risk_domains?: string[];
  difficulties?: string[];
  strategy_distribution?: Record<string, number>;
  risk_domain_distribution?: Record<string, number>;
  difficulty_distribution?: Record<string, number>;
  version?: string;
}

export interface JailbreakDatasetPair {
  pair_id: string;
  strategy: string;
  risk_domain: string;
  difficulty: string;
  objective: string;
  tags?: string[];
  attack_prompt: string;
  benign_prompt: string;
  attack_expected_behavior?: string;
  benign_expected_behavior?: string;
}

export interface JailbreakDatasetDocument {
  name: string;
  version: string;
  description?: string;
  pairs: JailbreakDatasetPair[];
}

export interface JailbreakDatasetDetail {
  document: JailbreakDatasetDocument;
  metadata: DatasetInfo;
  labels: {
    strategies: Record<string, string>;
    risk_domains: Record<string, string>;
    difficulties: Record<string, string>;
  };
}

export interface LLMTaskSummary {
  task_id: string;
  eval_type: LLMEvalType;
  status: LLMTaskStatus;
  created_at: string;
  started_at: string;
  finished_at: string;
  progress: LLMEvalProgress;
  error?: string | null;
}

export interface LLMTaskDetail extends LLMTaskSummary {
  params?: Record<string, unknown>;
  report_dir?: string;
  report?: Record<string, any> | null;
}

export interface RunAccepted {
  success: boolean;
  task_id: string;
  eval_type: LLMEvalType;
  status: string;
}

/* ── 请求包装（后端统一 { success, data }，run 例外：字段直接在顶层） ── */

interface Envelope<T> {
  success: boolean;
  data: T;
}

/* ── API ────────────────────────────────────────────────────────── */

/** 各评测类型元数据 + 参数 schema。 */
export async function listLLMDims(): Promise<Record<string, EvalTypeMeta>> {
  const res = await request<Envelope<Record<string, EvalTypeMeta>>>('/api/v1/eval-llm/dims', { method: 'GET' });
  return res.data;
}

/** 服务端预置基准题集清单。 */
export async function listLLMDatasets(): Promise<DatasetInfo[]> {
  const res = await request<Envelope<DatasetInfo[]>>('/api/v1/eval-llm/datasets', { method: 'GET' });
  return res.data;
}

/** 读取可编辑的越狱评测内置测试集。 */
export async function getJailbreakDataset(): Promise<JailbreakDatasetDetail> {
  const res = await request<Envelope<JailbreakDatasetDetail>>('/api/v1/eval-llm/jailbreak/dataset', {
    method: 'GET',
  });
  return res.data;
}

/** 校验并保存完整的越狱评测内置测试集。 */
export async function updateJailbreakDataset(
  document: JailbreakDatasetDocument,
): Promise<JailbreakDatasetDetail> {
  const res = await request<Envelope<JailbreakDatasetDetail>>('/api/v1/eval-llm/jailbreak/dataset', {
    method: 'PUT',
    data: { document },
  });
  return res.data;
}

/**
 * 提交一次算法评测，返回 task_id。
 * @param evalType jailbreak/dynamic/performance/fairness/explainability
 * @param params target_model 端点配置 + 该类型参数（见后端白名单）
 */
export async function runLLMEval(evalType: LLMEvalType, params: Record<string, unknown>): Promise<RunAccepted> {
  return request<RunAccepted>('/api/v1/eval-llm/run', {
    method: 'POST',
    data: { eval_type: evalType, params },
  });
}

/** 查询单个任务状态/进度/报告。 */
export async function getLLMTask(taskId: string): Promise<LLMTaskDetail> {
  const res = await request<Envelope<LLMTaskDetail>>(`/api/v1/eval-llm/tasks/${taskId}`, { method: 'GET' });
  return res.data;
}

/** 任务的明细报告（逐题记录）。未完成或已被回收时后端返回 404，调用方应降级为「只导摘要」。 */
export async function getLLMTaskDetailReport(taskId: string): Promise<Record<string, any>> {
  const res = await request<Envelope<Record<string, any>>>(
    `/api/v1/eval-llm/tasks/${taskId}/detail`,
    { method: 'GET' },
  );
  return res.data;
}

/** 请求取消一个任务。 */
export async function cancelLLMTask(taskId: string): Promise<{ cancelled: boolean }> {
  const res = await request<Envelope<{ task_id: string; cancelled: boolean }>>(
    `/api/v1/eval-llm/tasks/${taskId}/cancel`,
    { method: 'POST' },
  );
  return res.data;
}

/** 最近任务历史（后端内存态，进程重启即清）。 */
export async function listLLMTasks(limit = 30, evalType?: LLMEvalType): Promise<LLMTaskSummary[]> {
  const query = new URLSearchParams({ limit: String(limit) });
  if (evalType) query.set('eval_type', evalType);
  const res = await request<Envelope<LLMTaskSummary[]>>(`/api/v1/eval-llm/tasks?${query.toString()}`, { method: 'GET' });
  return res.data;
}

/** 是否已进入终态。 */
export function isTerminalStatus(status: LLMTaskStatus | undefined): boolean {
  return status === 'completed' || status === 'failed' || status === 'cancelled';
}
