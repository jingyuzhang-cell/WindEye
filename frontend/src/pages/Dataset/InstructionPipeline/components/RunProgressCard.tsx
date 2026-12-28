/**
 * 运行进度卡片 — 文件进度矩阵 + 计数统计 + 实时样本流 + 运行日志 + 取消
 *
 * 状态来源 store.run（SSE applyEvent 归约）：
 * - files：每文件 路由域 / 分块 x/y / 生成·增强·淘汰 / 状态
 * - samples：sample_saved 实时流（最新在前，≤200）
 * - stats：task_complete/cancelled/error 携带的最终计数
 */

import { StopOutlined } from '@ant-design/icons';
import { Alert, Button, Card, Col, Empty, Row, Space, Statistic, Table, Tag, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import React, { useEffect, useState } from 'react';

import { DOMAIN_LABELS, STRATEGY_LABELS } from '../constants';
import { useInstructionPipelineStore } from '../store';
import { useInstructionPipeline } from '../hooks/useInstructionPipeline';
import type { FileProgress, InstructionDomainKey } from '../types';

const { Text } = Typography;

const STATUS_META: Record<FileProgress['status'], { color: string; label: string }> = {
  pending: { color: 'default', label: '等待' },
  running: { color: 'processing', label: '处理中' },
  completed: { color: 'success', label: '完成' },
  skipped: { color: 'warning', label: '跳过' },
  error: { color: 'error', label: '失败' },
};

function typeTag(type: string): { color: string; label: string } {
  if (type === 'original') return { color: 'geekblue', label: '原始' };
  if (type.startsWith('augmented_')) {
    const strategy = type.slice('augmented_'.length);
    return { color: 'purple', label: STRATEGY_LABELS[strategy] ?? strategy };
  }
  return { color: 'default', label: type || '样本' };
}

/** 计时器（运行中每秒刷新；tick 仅用于触发重渲染） */
function useElapsed(startedAt: number, isRunning: boolean): string {
  const [, setTick] = useState(0);
  useEffect(() => {
    if (!isRunning) return undefined;
    const timer = window.setInterval(() => setTick((t) => t + 1), 1000);
    return () => window.clearInterval(timer);
  }, [isRunning]);
  if (!startedAt) return '—';
  const seconds = Math.max(0, Math.floor((Date.now() - startedAt) / 1000));
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

const RunProgressCard: React.FC = () => {
  const run = useInstructionPipelineStore((s) => s.run);
  const { cancelPipeline } = useInstructionPipeline();
  const elapsed = useElapsed(run.startedAt, run.isRunning);

  const totals = run.files.reduce(
    (acc, f) => ({
      generated: acc.generated + f.generated,
      augmented: acc.augmented + f.augmented,
      rejected: acc.rejected + f.rejected,
      chunks: acc.chunks + f.chunksDone,
      skipped: acc.skipped + (f.status === 'skipped' || f.status === 'error' ? 1 : 0),
      done: acc.done + (f.status === 'completed' ? 1 : 0),
    }),
    { generated: 0, augmented: 0, rejected: 0, chunks: 0, skipped: 0, done: 0 },
  );

  const columns: ColumnsType<FileProgress> = [
    {
      title: '文件',
      dataIndex: 'fileName',
      key: 'fileName',
      ellipsis: { showTitle: true },
      render: (name: string, record) => (
        <Space size={4}>
          <Text style={{ fontSize: 12 }}>{name}</Text>
          {record.error && <Tag color="error" style={{ marginRight: 0 }}>!</Tag>}
        </Space>
      ),
    },
    {
      title: '路由',
      dataIndex: 'routedDomain',
      key: 'routedDomain',
      width: 130,
      render: (domain: string | undefined, record) =>
        domain ? (
          <Space size={4}>
            <Tag color="cyan" style={{ marginRight: 0 }}>
              {DOMAIN_LABELS[domain as InstructionDomainKey] ?? domain}
            </Tag>
            <Text type="secondary" style={{ fontSize: 11 }}>
              {record.routedBy === 'pinned' ? '固定' : 'auto'}
            </Text>
          </Space>
        ) : (
          <Text type="secondary" style={{ fontSize: 12 }}>
            —
          </Text>
        ),
    },
    {
      title: '分块',
      key: 'chunks',
      width: 110,
      render: (_, record) => (
        <Text style={{ fontSize: 12 }}>
          {record.currentChunk ?? record.chunksDone}/{record.chunkCount ?? '—'}
          {record.totalRounds ? ` · R${record.currentRound ?? '?'}/${record.totalRounds}` : ''}
        </Text>
      ),
    },
    {
      title: '生成/增强/淘汰',
      key: 'counts',
      width: 150,
      render: (_, record) => (
        <Space size={6} style={{ fontSize: 12 }}>
          <Text type="success">{record.generated}</Text>/
          <Text style={{ color: '#722ed1' }}>{record.augmented}</Text>/
          <Text type="danger">{record.rejected}</Text>
        </Space>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      key: 'status',
      width: 80,
      render: (status: FileProgress['status'], record) => (
        <Tag color={STATUS_META[status].color} style={{ marginRight: 0 }} title={record.note ?? record.error}>
          {STATUS_META[status].label}
        </Tag>
      ),
    },
  ];

  const neverRan = !run.taskId;
  const finalStats = run.stats;

  return (
    <Card
      title="③ 构建进度"
      size="small"
      extra={
        run.isRunning ? (
          <Button size="small" danger icon={<StopOutlined />} onClick={() => void cancelPipeline()}>
            取消任务
          </Button>
        ) : run.taskId ? (
          <Text type="secondary" style={{ fontSize: 12 }}>
            taskId: {run.taskId}
          </Text>
        ) : null
      }
    >
      {neverRan ? (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="尚未启动任务 — 选择语料并点击「开始构建」" />
      ) : (
        <>
          {run.isRunning && (
            <Alert
              type="info"
              showIcon
              style={{ marginBottom: 12 }}
              message={`任务执行中 · 已用时 ${elapsed} · 已完成 ${totals.done}/${run.files.length} 文件`}
            />
          )}
          {run.finalStatus === 'completed' && (
            <Alert
              type="success"
              showIcon
              style={{ marginBottom: 12 }}
              message={`任务完成 · 耗时 ${finalStats?.elapsedSeconds ?? '—'}s · API ${finalStats?.apiCalls ?? '—'} 次`}
              description={
                finalStats
                  ? `文件 ${finalStats.files}（跳过 ${finalStats.filesSkipped}）· 分块 ${finalStats.chunksProcessed} · 生成 ${finalStats.generated} · 增强 ${finalStats.augmented} · 淘汰 ${finalStats.rejected} · 重复 ${finalStats.duplicates}`
                  : undefined
              }
            />
          )}
          {run.finalStatus === 'cancelled' && (
            <Alert type="warning" showIcon style={{ marginBottom: 12 }} message="任务已取消（已产生的样本已入库）" />
          )}
          {run.finalStatus === 'failed' && (
            <Alert type="error" showIcon style={{ marginBottom: 12 }} message={`任务失败: ${run.error ?? '未知错误'}`} />
          )}

          <Row gutter={12} style={{ marginBottom: 12 }}>
            <Col span={4}>
              <Statistic title="生成" value={finalStats?.generated ?? totals.generated} valueStyle={{ fontSize: 18 }} />
            </Col>
            <Col span={4}>
              <Statistic
                title="增强入库"
                value={finalStats?.augmented ?? totals.augmented}
                valueStyle={{ fontSize: 18, color: '#722ed1' }}
              />
            </Col>
            <Col span={4}>
              <Statistic
                title="Critic 淘汰"
                value={finalStats?.rejected ?? totals.rejected}
                valueStyle={{ fontSize: 18 }}
              />
            </Col>
            <Col span={4}>
              <Statistic title="分块完成" value={finalStats?.chunksProcessed ?? totals.chunks} valueStyle={{ fontSize: 18 }} />
            </Col>
            <Col span={4}>
              <Statistic title="跳过文件" value={finalStats?.filesSkipped ?? totals.skipped} valueStyle={{ fontSize: 18 }} />
            </Col>
            <Col span={4}>
              <Statistic title="API 调用" value={finalStats?.apiCalls ?? '—'} valueStyle={{ fontSize: 18 }} />
            </Col>
          </Row>

          <Table<FileProgress>
            rowKey="key"
            columns={columns}
            dataSource={run.files}
            size="small"
            pagination={false}
            style={{ marginBottom: 12 }}
          />

          <Row gutter={12}>
            <Col span={12}>
              <Card size="small" title={`实时样本流（${run.samples.length}）`} styles={{ body: { maxHeight: 260, overflowY: 'auto' } }}>
                {run.samples.length === 0 ? (
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    暂无入库样本
                  </Text>
                ) : (
                  run.samples.map((s) => {
                    const meta = typeTag(s.type);
                    return (
                      <div key={s.sampleId} style={{ padding: '3px 0', borderBottom: '1px solid rgba(0,0,0,0.04)' }}>
                        <Space size={6} wrap>
                          <Tag color={meta.color} style={{ marginRight: 0 }}>
                            {meta.label}
                          </Tag>
                          <Tag style={{ marginRight: 0 }}>{DOMAIN_LABELS[s.domain as InstructionDomainKey] ?? s.domain}</Tag>
                          {s.criticScore != null && (
                            <Tag color={s.criticScore >= 8 ? 'green' : 'orange'} style={{ marginRight: 0 }}>
                              {s.criticScore} 分
                            </Tag>
                          )}
                          <Text type="secondary" style={{ fontSize: 11 }}>
                            {s.time}
                          </Text>
                        </Space>
                        <div>
                          <Text ellipsis style={{ fontSize: 12, maxWidth: '100%' }} title={s.instruction}>
                            {s.instruction}
                          </Text>
                        </div>
                      </div>
                    );
                  })
                )}
              </Card>
            </Col>
            <Col span={12}>
              <Card size="small" title={`运行日志（${run.logs.length}）`} styles={{ body: { maxHeight: 260, overflowY: 'auto' } }}>
                {run.logs.map((log, i) => (
                  <div key={`${log.time}-${i}`} style={{ padding: '2px 0', fontSize: 12, lineHeight: 1.5 }}>
                    <Text type="secondary" style={{ fontSize: 11, marginRight: 6 }}>
                      {log.time}
                    </Text>
                    <Text
                      type={
                        log.level === 'error'
                          ? 'danger'
                          : log.level === 'success'
                            ? 'success'
                            : log.level === 'warning'
                              ? 'warning'
                              : undefined
                      }
                    >
                      {log.message}
                    </Text>
                  </div>
                ))}
              </Card>
            </Col>
          </Row>
        </>
      )}
    </Card>
  );
};

export default RunProgressCard;
