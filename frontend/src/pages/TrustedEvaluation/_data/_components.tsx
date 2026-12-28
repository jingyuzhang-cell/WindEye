import { ProCard, StatisticCard } from '@ant-design/pro-components';
import {
  CheckCircleOutlined,
  CloseCircleOutlined,
  DeleteOutlined,
  FileTextOutlined,
  InboxOutlined,
  MinusCircleOutlined,
  QuestionCircleOutlined,
  SyncOutlined,
} from '@ant-design/icons';
import { Alert, Button, Progress, Space, Table, Tag, Tooltip, Typography, Upload } from 'antd';
import type { UploadProps } from 'antd';
import React from 'react';
import type { DataEvalStatus, DataEvalTaskDetail } from '@/services/trusted-evaluation/dataEval';
import { fmt, fmtTime, levelColor, parseCsvPreview, statusMeta, TASK_COLOR } from './_shared';

const { Dragger } = Upload;
const { Text } = Typography;


interface CsvSlotState {
  /** 文件名 → File */
  file?: File;
  /** 读取出的列名*/
  columns: string[];
  /** 前几行预览 */
  rows: string[][];
  /** 是否已读入预览 */
  loaded: boolean;
  /** linePreview 模式下前几行原文预览（自由文本日志） */
  lines?: string[];
}

export const emptySlot = (): CsvSlotState => ({ columns: [], rows: [], loaded: false });

/** 自由文本日志预览：取前 n 条非空行原文。 */
function previewLines(text: string, n = 12): string[] {
  return text
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter((l) => l.length > 0)
    .slice(0, n);
}

/**
 * 处理一个上传文件：读取文本做客户端预览，返回可用于评测的 File。
 * @param linePreview 为 true 时不解析列名/列表格，仅按行原文预览。
 */
function handleFile(file: File, linePreview: boolean): Promise<CsvSlotState> {
  return new Promise((resolve) => {
    const reader = new FileReader();
    reader.onload = () => {
      const text = String(reader.result || '');
      if (linePreview) {
        resolve({ file, columns: [], rows: [], loaded: true, lines: previewLines(text) });
      } else {
        const { columns, rows } = parseCsvPreview(text, 10);
        resolve({ file, columns, rows, loaded: true });
      }
    };
    reader.onerror = () => resolve({ file, columns: [], rows: [], loaded: false });
    reader.readAsText(file);
  });
}


function humanSize(bytes?: number): string {
  if (bytes == null || Number.isNaN(bytes)) return '';
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  return `${(kb / 1024).toFixed(1)} MB`;
}

interface CsvSlotProps {
  label: string;
  slot: CsvSlotState;
  onChange: (s: CsvSlotState) => void;
  disabled?: boolean;
  /** 标题旁的小问号悬停解释（可选） */
  tip?: string;
  /** 接受的文件扩展名（缺省 .csv,.txt,.tsv） */
  accept?: string;
  /** 拖拽区主文案（缺省「点击或拖拽 CSV 到此处」） */
  dragText?: string;
  /** 拖拽区副文案（缺省「编码支持 utf-8 / gbk」） */
  hintText?: string;
  /** 按行原文预览 */
  linePreview?: boolean;
}

export function CsvSlot({
  label,
  slot,
  onChange,
  disabled,
  tip,
  accept,
  dragText,
  hintText,
  linePreview,
}: CsvSlotProps) {
  const titleNode =
    tip != null ? (
      <span>
        {label}{' '}
        <Tooltip title={tip}>
          <QuestionCircleOutlined style={{ color: '#8c8c8c' }} />
        </Tooltip>
      </span>
    ) : (
      label
    );
  const uploadProps: UploadProps = {
    accept: accept ?? '.csv,.txt,.tsv',
    maxCount: 1,
    disabled,
    showUploadList: false,
    beforeUpload: (file) => {
      handleFile(file as File, linePreview === true).then(onChange);
      return false; // 阻止自动上传
    },
  };

  const file = slot.file;

  return (
    <ProCard
      size="small"
      title={titleNode}
      bordered
      style={{ marginBottom: 8 }}
    >
      {file ? (
        /* 已有文件：不再提供上传入口，只显示已上传文件 + 可移除 */
        <Space direction="vertical" style={{ width: '100%' }} size={8}>
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 8,
              background: '#f6ffed',
              border: '1px solid #b7eb8f',
              borderRadius: 6,
              padding: '8px 12px',
            }}
          >
            <FileTextOutlined style={{ color: '#52c41a', fontSize: 16 }} />
            <Text strong style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {file.name}
            </Text>
            <Text type="secondary" style={{ fontSize: 12 }}>
              {humanSize(file.size)}
            </Text>
            <Button
              size="small"
              type="text"
              danger
              icon={<DeleteOutlined />}
              onClick={() => onChange(emptySlot())}
            >
              移除
            </Button>
          </div>
          {/* 已选文件预览 */}
          {linePreview === true ? (
            <pre
              style={{
                marginTop: 0,
                marginBottom: 0,
                maxHeight: 220,
                overflow: 'auto',
                fontSize: 12,
                lineHeight: 1.5,
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-all',
                background: '#fafafa',
                padding: 8,
                borderRadius: 4,
              }}
            >
              {(slot.lines ?? []).join('\n')}
            </pre>
          ) : slot.columns.length > 0 ? (
            <>
              <div style={{ marginTop: 0, color: '#888' }}>
                列（{slot.columns.length}）：{slot.columns.join('、')}
              </div>
              {slot.rows.length > 0 && (
                <Table
                  size="small"
                  pagination={false}
                  style={{ marginTop: 8 }}
                  dataSource={slot.rows.map((r, i) => ({ key: i, ...r }))}
                  columns={slot.columns.slice(0, 12).map((c, i) => ({
                    title: c,
                    dataIndex: String(i),
                    key: c,
                    ellipsis: true,
                    width: 140,
                  }))}
                  scroll={{ x: true }}
                />
              )}
            </>
          ) : (
            <div style={{ marginTop: 0 }}>
              <Alert type="warning" showIcon message="未能解析该文件列名，请确认是带表头的 CSV" />
            </div>
          )}
        </Space>
      ) : (
        <Dragger {...uploadProps}>
          <p className="ant-upload-drag-icon">
            <InboxOutlined />
          </p>
          <p className="ant-upload-text">{dragText ?? '点击或拖拽 CSV 到此处'}</p>
          <p className="ant-upload-hint">{hintText ?? '编码支持 utf-8 / gbk'}</p>
        </Dragger>
      )}
    </ProCard>
  );
}

/* 评测方法简介*/

export function EvalIntro({ children }: { children: React.ReactNode }) {
  return (
    <ProCard size="small" bordered style={{ marginBottom: 8 }}>
      <Alert type="info" showIcon message={children} />
    </ProCard>
  );
}

/* 结果指标 */

export interface MetricCardData {
  label: string;
  value: unknown;
  /** 判级文本（用于着色 / 说明），可为空 */
  level?: string | null;
  /** 直接指定值颜色，供"越大越坏/越小越坏"需反向映射的指标使用 */
  color?: string;
  help?: string;
}

export function MetricCards({ metrics }: { metrics: MetricCardData[] }) {
  return (
    <ProCard gutter={16} style={{ marginBlockEnd: 8 }}>
      {metrics.map((m) => {
        const color = m.color ?? (m.level ? levelColor(m.level) : undefined);
        return (
          <StatisticCard
            key={m.label}
            statistic={{
              title: m.label,
              value: fmt(m.value, 4),
              valueStyle: color ? { color } : undefined,
              tip: m.help,
            }}
            style={{ minWidth: 180 }}
          />
        );
      })}
    </ProCard>
  );
}

/* ── 任务状态 / 进度（数据评测 job 契约） ─────────────────────────── */

/** 任务状态 Tag */
function DataTaskStatusTag({ status }: { status?: DataEvalStatus | string }) {
  const meta = statusMeta(status);
  return <Tag color={meta.color}>{meta.label}</Tag>;
}

/**
 * 运行中/排队任务进度卡。数据评测无内部数字进度（引擎黑盒只回完整结果），
 * 故恒为不确定进度条（indeterminate），展示状态 + 阶段文案 + 最近日志行。
 */
export function DataTaskProgressPanel({ task }: { task: DataEvalTaskDetail }) {
  const { progress, status } = task;
  const stage = progress?.stage || status;
  const queued = status === 'queued';
  const icon =
    status === 'completed' ? <CheckCircleOutlined style={{ color: TASK_COLOR.ok }} /> :
    status === 'failed' ? <CloseCircleOutlined style={{ color: TASK_COLOR.bad }} /> :
    status === 'cancelled' ? <MinusCircleOutlined style={{ color: TASK_COLOR.gray }} /> :
    <SyncOutlined spin style={{ color: TASK_COLOR.info }} />;

  const statusText = queued ? '已排队，等待调度…' : stage || '运行中…';
  const tipText =
    status === 'failed' ? (task.error || '评测失败') :
    status === 'cancelled' ? '任务已取消。' :
    progress?.detail ? progress.detail : undefined;

  return (
    <ProCard bordered style={{ marginBottom: 8 }}>
      <Space size={12} align="start" wrap>
        <span style={{ fontSize: 18 }}>{icon}</span>
        <div style={{ minWidth: 260, flex: 1 }}>
          <Space wrap>
            <DataTaskStatusTag status={status} />
            <Typography.Text strong>{statusText}</Typography.Text>
            <Typography.Text type="secondary">{fmtTime(task.started_at || task.created_at)}</Typography.Text>
          </Space>
          <Progress showInfo={false} style={{ marginTop: 4 }} />
          {tipText ? (
            <Typography.Text
              type="secondary"
              style={{ display: 'block', marginTop: 2, whiteSpace: 'pre-wrap', fontSize: 12 }}
            >
              {tipText}
            </Typography.Text>
          ) : null}
          {queued ? (
            <Typography.Text type="secondary" style={{ display: 'block', fontSize: 12 }}>
              同一时刻只跑一个评测任务；前面有任务在跑时会排队。
            </Typography.Text>
          ) : null}
        </div>
      </Space>
    </ProCard>
  );
}

/* ── 任务历史表已上移至 ../_history.tsx（统一数据族 + 算法族）───────── */
