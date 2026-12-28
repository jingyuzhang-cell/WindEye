/**
 * 数据评测（/api/v1/eval-data）前端服务。
 * - POST /api/v1/eval-data/run                     
 * - GET  /api/v1/eval-data/tasks/{id}     
 * - POST /api/v1/eval-data/tasks/{id}/cancel
 * - GET  /api/v1/eval-data/tasks         
 */
import { request } from '@umijs/max';


/** 一次评测的完整结果（任务完成时随 task.report 返回） */
export interface EvalResult {
  eval_dim: string;
  data_path: unknown;
  sample_count: number | { base?: number; target?: number; ref?: number };
  params_used: Record<string, unknown>;
  measurement: any;
  /** 操作合规评测的自由文本日志解析统计：{parsed, dropped, dropped_no_ts, dropped_no_user}（仅 free_text 模式回传） */
  free_text_stats?: { parsed?: number; dropped?: number; dropped_no_ts?: number; dropped_no_user?: number };
}

export type DataEvalStatus = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';

export interface DataEvalProgress {
  stage: string;
  done?: number;
  total?: number;
  detail?: string;
}

export interface DataEvalTaskSummary {
  task_id: string;
  eval_dim: string;
  status: DataEvalStatus;
  created_at: string;
  started_at: string;
  finished_at: string;
  progress: DataEvalProgress;
  error?: string | null;
}

export interface DataEvalTaskDetail extends DataEvalTaskSummary {
  params?: Record<string, unknown>;
  report?: EvalResult | null;
}

export interface DataEvalRunAccepted {
  success: boolean;
  task_id: string;
  eval_dim: string;
  status: string;
}


interface Envelope<T> {
  success: boolean;
  data: T;
}


/**
 * 提交一次数据评测，立即返回 task_id（任务在后台子进程执行，轮询 /tasks/{id}）。
 * @param files 文件字段名 → File（如 { csv } / { csv_base, csv_target } / { csv_ref, csv_target }）
 */
export async function submitEvalTask(opts: {
  evalDim: string;
  params: Record<string, unknown>;
  files: Record<string, File>;
}): Promise<DataEvalRunAccepted> {
  const { evalDim, params, files } = opts;
  const form = new FormData();
  form.append('eval_dim', evalDim);
  form.append('params', JSON.stringify(params));
  Object.entries(files).forEach(([role, file]) => form.append(role, file));

  const res = await request<DataEvalRunAccepted>('/api/v1/eval-data/run', {
    method: 'POST',
    data: form,
  });
  return res;
}

/** 查询单个任务状态/进度/评测结果。 */
export async function getEvalTask(taskId: string): Promise<DataEvalTaskDetail> {
  const res = await request<Envelope<DataEvalTaskDetail>>(`/api/v1/eval-data/tasks/${taskId}`, { method: 'GET' });
  return res.data;
}

/** 请求取消一个任务。 */
export async function cancelEvalTask(taskId: string): Promise<{ task_id: string; cancelled: boolean }> {
  const res = await request<Envelope<{ task_id: string; cancelled: boolean }>>(
    `/api/v1/eval-data/tasks/${taskId}/cancel`,
    { method: 'POST' },
  );
  return res.data;
}

/** 最近任务历史（后端内存态，进程重启即清）。 */
export async function listEvalTasks(limit = 30): Promise<DataEvalTaskSummary[]> {
  const res = await request<Envelope<DataEvalTaskSummary[]>>(`/api/v1/eval-data/tasks?limit=${limit}`, { method: 'GET' });
  return res.data;
}

export function isTerminalStatus(status: DataEvalStatus | undefined): boolean {
  return status === 'completed' || status === 'failed' || status === 'cancelled';
}
