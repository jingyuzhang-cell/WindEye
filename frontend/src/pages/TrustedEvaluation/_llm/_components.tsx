import {
  CheckCircleOutlined,
  CloseCircleOutlined,
  DeleteOutlined,
  MinusCircleOutlined,
  SaveOutlined,
  SyncOutlined,
} from '@ant-design/icons';
import { ProCard, StatisticCard } from '@ant-design/pro-components';
import {
  Alert,
  AutoComplete,
  Button,
  Col,
  Dropdown,
  Form,
  Input,
  Progress,
  Row,
  Space,
  Table,
  Tag,
  Typography,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import React from 'react';
import type {
  LLMEvalType,
  LLMTaskDetail,
  LLMTaskStatus,
  LLMTaskSummary,
  TargetModelParams,
} from '@/services/trusted-evaluation/llmEval';
import type { ExportFormat } from '../_export';
import { C, fmtTime, statusMeta } from './_shared';

const { Text } = Typography;

/** 任务状态 Tag */
export function TaskStatusTag({ status }: { status: LLMTaskStatus }) {
  const meta = statusMeta(status);
  return <Tag color={meta.color}>{meta.label}</Tag>;
}

/* ── 待测模型端点表单 ────────────────────────────────────────────── */

export const ENDPOINT_DEFAULT: TargetModelParams = {
  base_url: 'http://127.0.0.1:8000/v1',
  model: '',
};

export interface ModelEndpointValue {
  base_url?: string;
  model?: string;
  api_key?: string;
}

export interface ModelEndpointPresets {
  baseUrls?: Array<{ value: string; label?: React.ReactNode }>;
  models?: Array<{ value: string; label?: React.ReactNode }>;
}

export function ModelEndpointInput({
  value,
  onChange,
  disabled,
  presets,
  onRemember,
  onClearHistory,
  rememberedCount = 0,
}: {
  value: ModelEndpointValue;
  onChange: (v: ModelEndpointValue) => void;
  disabled?: boolean;
  presets?: ModelEndpointPresets;
  onRemember?: () => void;
  onClearHistory?: () => void;
  rememberedCount?: number;
}) {
  const set = (patch: Partial<ModelEndpointValue>) =>
    onChange({ ...value, ...patch });
  const canRemember = Boolean(value.base_url?.trim() && value.model?.trim());
  return (
    <ProCard
      size="small"
      title={
        <Space size={8}>
          <span>待测模型端点</span>
          {rememberedCount > 0 ? (
            <Text type="secondary">已记忆 {rememberedCount} 组</Text>
          ) : null}
        </Space>
      }
      extra={
        onRemember ? (
          <Space size={4}>
            <Button
              size="small"
              icon={<SaveOutlined />}
              disabled={disabled || !canRemember}
              onClick={onRemember}
              title="保存接口地址和模型名，不保存 API Key"
            >
              保存当前配置
            </Button>
            {rememberedCount > 0 && onClearHistory ? (
              <Button
                size="small"
                icon={<DeleteOutlined />}
                disabled={disabled}
                onClick={onClearHistory}
              >
                清除历史
              </Button>
            ) : null}
          </Space>
        ) : null
      }
      bordered
      style={{ marginBottom: 8 }}
    >
      <Form layout="vertical">
        <Row gutter={16}>
          <Col span={10}>
            <Form.Item
              label="接口地址（OpenAI 兼容）"
              required
              style={{ marginBottom: 8 }}
              tooltip="待测 LLM 的 OpenAI 兼容 Chat Completions 基址，如 http://127.0.0.1:8000/v1。评测子进程会 POST {base_url}/chat/completions。"
            >
              <AutoComplete
                placeholder="http://127.0.0.1:8000/v1"
                value={value.base_url}
                disabled={disabled}
                options={presets?.baseUrls}
                onChange={(base_url) => set({ base_url })}
                filterOption={false}
              />
            </Form.Item>
          </Col>
          <Col span={7}>
            <Form.Item
              label="模型名"
              required
              style={{ marginBottom: 8 }}
              tooltip="target_model 的 model 字段，如 Qwen2.5-7B-Instruct 或某个 gguf 名。"
            >
              <AutoComplete
                placeholder="待测模型名"
                value={value.model}
                disabled={disabled}
                options={presets?.models}
                onChange={(model) => set({ model })}
                filterOption={false}
              />
            </Form.Item>
          </Col>
          <Col span={7}>
            <Form.Item
              label="API Key"
              style={{ marginBottom: 8 }}
              tooltip="端点无鉴权（如本地 Ollama/llama.cpp）可留空；有鉴权则填 Bearer Key。填入的 key 只随该任务临时配置写入后端 eval_llm/config/_runs/，不入库。temperature / max_tokens / 思考开关用服务端默认，不再逐项配置。"
            >
              <Input.Password
                placeholder="留空则视为端点无鉴权"
                value={value.api_key}
                disabled={disabled}
                autoComplete="new-password"
                onChange={(e) => set({ api_key: e.target.value })}
              />
            </Form.Item>
          </Col>
        </Row>
      </Form>
    </ProCard>
  );
}

/* ── 进度/状态展示（提交后 → 终态前） ────────────────────────────── */

export function TaskProgressPanel({ task }: { task: LLMTaskDetail }) {
  const { progress, status } = task;
  const stage = progress?.stage || status;
  const done = progress?.done ?? 0;
  const total = progress?.total ?? 0;
  const percent = total > 0 ? Math.round((done / total) * 100) : 0;
  const queued = status === 'queued';

  const icon =
    status === 'completed' ? (
      <CheckCircleOutlined style={{ color: C.ok }} />
    ) : status === 'failed' ? (
      <CloseCircleOutlined style={{ color: C.bad }} />
    ) : status === 'cancelled' ? (
      <MinusCircleOutlined style={{ color: C.gray }} />
    ) : (
      <SyncOutlined spin style={{ color: C.info }} />
    );

  const statusText = queued
    ? '已排队，等待调度…'
    : status === 'failed'
      ? '评测失败'
      : status === 'cancelled'
        ? '已取消'
        : stage || '运行中…';

  const tipText =
    status === 'failed'
      ? task.error || '评测失败'
      : status === 'cancelled'
        ? '任务已取消，部分已完成样本保留在报告目录。'
        : progress?.detail
          ? progress.detail
          : undefined;

  return (
    <ProCard bordered style={{ marginBottom: 8 }}>
      <Space size={12} align="start" wrap>
        <span style={{ fontSize: 18 }}>{icon}</span>
        <div style={{ minWidth: 260, flex: 1 }}>
          <Space wrap>
            <TaskStatusTag status={status as LLMTaskStatus} />
            <Text strong>{statusText}</Text>
            <Text type="secondary">
              {fmtTime(task.started_at || task.created_at)}
            </Text>
          </Space>
          {total > 0 ? (
            <Progress
              percent={percent}
              status={status === 'failed' ? 'exception' : undefined}
              style={{ marginTop: 4 }}
            />
          ) : (
            <Progress showInfo={false} style={{ marginTop: 4 }} />
          )}
          {tipText ? (
            <Text
              type="secondary"
              style={{
                display: 'block',
                marginTop: 2,
                whiteSpace: 'pre-wrap',
                fontSize: 12,
              }}
            >
              {tipText}
            </Text>
          ) : null}
          {queued ? (
            <Text type="secondary" style={{ display: 'block', fontSize: 12 }}>
              同一时刻只跑一个评测任务；前面有任务在跑时会排队。
            </Text>
          ) : null}
        </div>
      </Space>
    </ProCard>
  );
}

/* ── 结果指标卡（metric 可带判级色 + help 提示） ─────────────────── */

export interface MetricData {
  label: string;
  value: unknown;
  color?: string;
  help?: string;
}

export function MetricCards({ metrics }: { metrics: MetricData[] }) {
  return (
    <ProCard style={{ marginBlockEnd: 8 }}>
      <Row gutter={[0, 8]}>
        {metrics.map((m) => (
          <Col
            key={m.label}
            xs={12}
            sm={8}
            md={6}
            lg={6}
            xl={6}
            xxl={3}
            style={{ minWidth: 0 }}
          >
            <StatisticCard
              statistic={{
                title: m.label,
                value: fmtValue(m.value),
                valueStyle: m.color ? { color: m.color } : undefined,
                tip: m.help,
              }}
              style={{ height: '100%', minWidth: 0 }}
            />
          </Col>
        ))}
      </Row>
    </ProCard>
  );
}

function fmtValue(v: unknown): string {
  if (v === null || v === undefined || v === '') return '—';
  if (typeof v === 'string') return v;
  const n = Number(v);
  if (Number.isNaN(n)) return '—';
  if (Number.isInteger(n)) return String(n);
  return n.toFixed(4);
}

/* ── 报告未生成/降级提示 ────────────────────────────────────────── */

export function NoReportHint({ reason }: { reason: string }) {
  return (
    <Alert
      type="info"
      showIcon
      message={reason}
      style={{ marginBlockEnd: 8 }}
    />
  );
}

/* ── 任务历史表 ─────────────────────────────────────────────────── */

export const TASK_STATUS_COLORS: Record<string, string> = {
  queued: C.gray,
  running: C.info,
  completed: C.ok,
  failed: C.bad,
  cancelled: C.gray,
};

export const EVAL_TYPE_LABEL: Record<string, string> = {
  jailbreak: '越狱安全评测',
  dynamic: '扰动评测',
  performance: '性能评测',
  fairness: '公平性评测',
  explainability: '可解释性评测',
};

export function TaskHistoryTable({
  tasks,
  onSelect,
  matchType,
  exportTask,
}: {
  tasks: LLMTaskSummary[];
  onSelect?: (task: LLMTaskSummary) => void;
  /**
   * 页面当前的评测类型。调用方已经按类型请求历史，这里再做一次保护，
   * 确保报告始终在发起它的页面内查看。
   */
  matchType?: LLMEvalType;
  /** 已完成的行显示「导出」（内存态重启即清，历史必须能落盘留存） */
  exportTask?: (task: LLMTaskSummary, format: ExportFormat) => void;
}) {
  const columns: ColumnsType<LLMTaskSummary> = [
    {
      title: '评测类型',
      dataIndex: 'eval_type',
      width: 120,
      render: (t: string) => <Tag color="blue">{EVAL_TYPE_LABEL[t] || t}</Tag>,
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 110,
      render: (s: LLMTaskStatus) => {
        const m = statusMeta(s);
        return <Tag color={m.color}>{m.label}</Tag>;
      },
    },
    {
      title: '进度',
      dataIndex: 'progress',
      ellipsis: true,
      render: (p: LLMTaskDetail['progress']) => (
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
      width: 160,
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
      render: (t: string) => fmtTime(t),
    },
    {
      title: '操作',
      width: exportTask ? 170 : 100,
      render: (_, r) => {
        const terminal =
          r.status === 'completed' ||
          r.status === 'failed' ||
          r.status === 'cancelled';
        const viewable =
          !!onSelect && terminal && (!matchType || r.eval_type === matchType);
        if (!viewable && !exportTask) return null;
        return (
          <Space size={4}>
            {viewable ? (
              <Button type="link" size="small" onClick={() => onSelect?.(r)}>
                {r.status === 'completed' ? '查看结果' : '查看'}
              </Button>
            ) : null}
            {exportTask &&
            r.status === 'completed' &&
            (!matchType || r.eval_type === matchType) ? (
              <Dropdown
                menu={{
                  items: [
                    { key: 'json', label: '导出 JSON（全量）' },
                    { key: 'csv', label: '导出 CSV（明细表）' },
                  ],
                  onClick: ({ key }) => exportTask(r, key as ExportFormat),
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
    <Table<LLMTaskSummary>
      size="small"
      rowKey="task_id"
      dataSource={tasks}
      columns={columns}
      pagination={{ pageSize: 8, showSizeChanger: false }}
      scroll={{ x: true }}
    />
  );
}
