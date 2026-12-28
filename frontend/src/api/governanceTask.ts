import { request } from '@umijs/max';

/** 监管任务闭环 API（Phase 5） */

export type TaskStatus = 'pending' | 'running' | 'completed' | 'cancelled';
export type CheckResult = 'pass' | 'warning' | 'violation';
export type RiskChange = 'increase' | 'stable' | 'decrease';

export interface SupervisionTaskItem {
  id: number;
  task_no: string;
  batch_id: number | null;
  batch_no: string | null;
  subject_id: string | null;
  subject_name: string;
  task_type: string;
  risk_level: number | null;
  status: TaskStatus;
  handler: string | null;
  deadline: string | null;
  created_by: string | null;
  updated_by: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface SupervisionResultItem {
  id: number;
  task_id: number;
  subject_name: string;
  check_result: CheckResult;
  risk_change: RiskChange | null;
  description: string | null;
  attachment: string | null;
  operator: string | null;
  created_at: string | null;
}

export interface TaskListResponse {
  total: number;
  data: SupervisionTaskItem[];
}

export interface CreateFromSamplingResponse {
  success: boolean;
  created: number;
  task_ids: number[];
  batch_no?: string;
  skipped?: boolean;
  message?: string;
  error?: string;
}

export interface SubmitResultResponse {
  success: boolean;
  task: SupervisionTaskItem;
  result: SupervisionResultItem;
  risk_updated: boolean;
  risk_before: number | null;
  risk_after: number | null;
}

export const taskApi = {
  /** 抽样批次 → 生成监管任务 */
  createFromSampling: (batchId: number) =>
    request<CreateFromSamplingResponse>('/api/v1/governance/task/create-from-sampling', {
      method: 'POST',
      data: { batch_id: batchId },
    }),
  /** 任务列表 */
  list: (params: Record<string, any>) =>
    request<TaskListResponse>('/api/v1/governance/tasks', { params }),
  /** 任务详情（含检查结果） */
  detail: (id: number) =>
    request<SupervisionTaskItem & { results: SupervisionResultItem[] }>(
      `/api/v1/governance/tasks/${id}`,
    ),
  /** 提交检查结果 */
  submitResult: (id: number, data: Record<string, any>) =>
    request<SubmitResultResponse>(`/api/v1/governance/tasks/${id}/result`, {
      method: 'POST',
      data,
    }),
};
