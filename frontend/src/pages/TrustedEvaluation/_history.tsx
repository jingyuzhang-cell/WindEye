import { ProCard } from '@ant-design/pro-components';
import { Alert, Button, Dropdown, Space, Table, Tag, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { history, useSearchParams } from '@umijs/max';
import { useEffect, useRef, useState } from 'react';
import type { DataEvalStatus, DataEvalTaskSummary } from '@/services/trusted-evaluation/dataEval';
import { getEvalTask, listEvalTasks } from '@/services/trusted-evaluation/dataEval';
import type { LLMTaskSummary } from '@/services/trusted-evaluation/llmEval';
import { getLLMTask, getLLMTaskDetailReport, listLLMTasks } from '@/services/trusted-evaluation/llmEval';
import type { ExportFormat } from './_export';
import { runExport } from './_export';
import { statusMeta } from './_llm/_shared';
import { getCompactReport } from './_llm/_shell';

const { Text } = Typography;

export type TaskFamily = 'data' | 'llm';

export interface UnifiedTask {
  task_id: string;
  kind: string;
  family: TaskFamily;
  status: string;
  created_at: string;
  started_at: string;
  finished_at: string;
  progress?: { stage?: string; detail?: string };
  error?: string | null;
}

const KIND_META: Record<string, { label: string; path: string; extra?: string }> = {
  fairness_check: { label: '公平性评测', path: '/trusted-evaluation/data-fairness' },
  data_drift: { label: '漂移评测（数值）', path: '/trusted-evaluation/data-drift', extra: 'mode=data' },
  text_drift: { label: '漂移评测（文本）', path: '/trusted-evaluation/data-drift', extra: 'mode=text' },
  // compliance_check: { label: '数据操作合规评测', path: '/trusted-evaluation/data-compliance' },
  jailbreak: { label: '算法越狱安全评测', path: '/trusted-evaluation/llm-jailbreak' },
  dynamic: { label: '算法扰动评测', path: '/trusted-evaluation/llm-dynamic' },
  performance: { label: '算法性能评测', path: '/trusted-evaluation/llm-performance' },
  fairness: { label: '算法公平性评测', path: '/trusted-evaluation/llm-fairness' },
  explainability: { label: '算法可解释性评测', path: '/trusted-evaluation/llm-explainability' },
};

export const kindLabel = (kind: string): string => KIND_META[kind]?.label || kind;

const isTerminal = (status: string): boolean =>
  status === 'completed' || status === 'failed' || status === 'cancelled';

export function gotoTask(row: UnifiedTask): void {
  const meta = KIND_META[row.kind];
  if (!meta) return;
  const query = [meta.extra, `task=${row.task_id}`].filter(Boolean).join('&');
  history.push(`${meta.path}?${query}`);
}

function toUnified(t: DataEvalTaskSummary | LLMTaskSummary, family: TaskFamily): UnifiedTask {
  const kind = family === 'data' ? (t as DataEvalTaskSummary).eval_dim : (t as LLMTaskSummary).eval_type;
  return {
    task_id: t.task_id,
    kind,
    family,
    status: t.status,
    created_at: t.created_at,
    started_at: t.started_at,
    finished_at: t.finished_at,
    progress: t.progress,
    error: t.error,
  };
}

export async function loadAllTasks(limit = 30): Promise<UnifiedTask[]> {
  const [data, llm] = await Promise.all([
    listEvalTasks(limit).catch(() => [] as DataEvalTaskSummary[]),
    listLLMTasks(limit).catch(() => [] as LLMTaskSummary[]),
  ]);
  return [
    ...data.map((t) => toUnified(t, 'data')),
    ...llm.map((t) => toUnified(t, 'llm')),
  ].sort((a, b) => (b.created_at || '').localeCompare(a.created_at || ''));
}

async function exportData(row: UnifiedTask, format: ExportFormat) {
  const detail = await getEvalTask(row.task_id);
  runExport(
    {
      kind: row.kind,
      meta: {
        task_id: detail.task_id,
        eval_dim: detail.eval_dim,
        状态: statusMeta(detail.status).label,
        提交时间: detail.created_at,
        开始时间: detail.started_at,
        结束时间: detail.finished_at,
        ...(detail.params || {}),
      },
      payload: (detail.report as any)?.measurement,
      raw: detail.report,
    },
    format,
  );
}

async function exportLlm(row: UnifiedTask, format: ExportFormat) {
  const detail = await getLLMTask(row.task_id);
  const compact = getCompactReport(detail);
  let full: unknown;
  if (format === 'json') {
    full = await getLLMTaskDetailReport(row.task_id).catch(() => undefined);
  }
  runExport(
    {
      kind: row.kind,
      meta: {
        task_id: detail.task_id,
        eval_type: detail.eval_type,
        状态: statusMeta(detail.status).label,
        提交时间: detail.created_at,
        开始时间: detail.started_at,
        结束时间: detail.finished_at,
        ...(detail.params || {}),
      },
      payload: compact,
      raw: detail.report,
      detail: full,
    },
    format,
  );
}

export function usePinnedTask(
  view: (taskId: string) => Promise<unknown>,
  enabled = true,
): { pinnedId: string | null; clearPinned: () => void } {
  const [searchParams, setSearchParams] = useSearchParams();
  const pinnedId = searchParams.get('task');
  const handledRef = useRef<string | null>(null);

  useEffect(() => {
    if (!enabled || !pinnedId || handledRef.current === pinnedId) return;
    handledRef.current = pinnedId;
    Promise.resolve(view(pinnedId)).catch(() => {});
  }, [enabled, pinnedId, view]);

  const clearPinned = () => {
    handledRef.current = null;
    if (!pinnedId) return;
    const next = new URLSearchParams(searchParams);
    next.delete('task');
    setSearchParams(next, { replace: true });
  };

  return { pinnedId: enabled ? pinnedId : null, clearPinned };
}

export interface TaskHistoryPanelProps {
  refreshKey?: unknown;
  anchorId?: string;
  kinds?: string[];
}

export function TaskHistoryPanel({ refreshKey, anchorId, kinds }: TaskHistoryPanelProps) {
  const [tasks, setTasks] = useState<UnifiedTask[]>([]);
  const [error, setError] = useState<string>();

  useEffect(() => {
    loadAllTasks(100).then(setTasks).catch(() => undefined);
  }, [refreshKey]);

  const [searchParams] = useSearchParams();
  const pinnedId = searchParams.get('task');
  useEffect(() => {
    if (!pinnedId || !anchorId) return;
    window.setTimeout(() => {
      const el = document.getElementById(anchorId);
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 200);
  }, [pinnedId, anchorId]);

  const handleExport = async (row: UnifiedTask, format: ExportFormat) => {
    setError(undefined);
    try {
      if (row.family === 'data') await exportData(row, format);
      else await exportLlm(row, format);
    } catch (e: any) {
      setError(`导出失败：${e?.message || '任务已不在内存中'}`);
    }
  };

  const shown = kinds && kinds.length > 0 ? tasks.filter((t) => kinds.includes(t.kind)) : tasks;

  const columns: ColumnsType<UnifiedTask> = [
    {
      title: '评测类型',
      dataIndex: 'kind',
      width: 190,
      render: (k: string, r) => (
        <Tag color={r.family === 'data' ? 'blue' : 'purple'}>{kindLabel(k)}</Tag>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 100,
      render: (s: string) => {
        const m = statusMeta(s as DataEvalStatus);
        return <Tag color={m.color}>{m.label}</Tag>;
      },
    },
    {
      title: '进度',
      dataIndex: 'progress',
      ellipsis: true,
      render: (p: UnifiedTask['progress']) => (
        <Text type="secondary" style={{ fontSize: 12 }}>
          {p?.stage || '—'}
          {p?.detail ? `：${p.detail}` : ''}
        </Text>
      ),
    },
    {
      title: '任务 ID',
      dataIndex: 'task_id',
      ellipsis: true,
      width: 180,
      render: (id: string) => (
        <Text copyable={{ text: id }} style={{ fontSize: 12 }}>
          {id}
        </Text>
      ),
    },
    {
      title: '提交时间',
      dataIndex: 'created_at',
      width: 170,
      render: (t: string) => <Text style={{ fontSize: 12 }}>{t ? t.replace('T', ' ').slice(0, 19) : '—'}</Text>,
    },
    {
      title: '操作',
      width: 170,
      fixed: 'right',
      render: (_, r) => {
        if (!isTerminal(r.status)) return null;
        return (
          <Space size={4}>
            <Button type="link" size="small" onClick={() => gotoTask(r)}>
              {r.status === 'completed' ? '查看结果' : '查看'}
            </Button>
            {r.status === 'completed' ? (
              <Dropdown
                menu={{
                  items: [
                    { key: 'json', label: '导出 JSON（含逐题明细）' },
                    { key: 'csv', label: '导出 CSV（明细表）' },
                  ],
                  onClick: ({ key }) => handleExport(r, key as ExportFormat),
                }}
              >
                <Button type="link" size="small">
                  导出
                </Button>
              </Dropdown>
            ) : null}
          </Space>
        );
      },
    },
  ];

  return (
    <ProCard title="当前页面评测历史" size="small" bordered>
      {error ? <Alert type="error" showIcon message={error} style={{ marginBottom: 8 }} /> : null}
      {shown.length === 0 ? (
        <Alert type="info" showIcon message="还没有任务记录。" />
      ) : (
        <>
          {/* <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 8 }}
            message="历史只存在于当前进程，服务重启即清空。"
            description="需要留档的结果请点「导出」存本地"
          /> */}
          <Table<UnifiedTask>
            size="small"
            rowKey="task_id"
            dataSource={shown}
            columns={columns}
            pagination={{ pageSize: 8, showSizeChanger: false }}
            scroll={{ x: true }}
          />
        </>
      )}
    </ProCard>
  );
}
