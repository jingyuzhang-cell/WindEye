/**
 * 采集进度卡片 — 子阶段聚合进度 + 实时日志 + 取消/摘要
 *
 * 数据来自 store.runs[domain].stageProgress（source_progress 事件驱动），
 * 日志 newest-first（store 已按时间倒序插入，滚动区直接渲染）。
 */

import { StopOutlined } from '@ant-design/icons';
import { Alert, Button, Card, Empty, Progress, Space, Tag, Typography } from 'antd';
import React from 'react';

import { useDatasetCrawl } from '../hooks/useDatasetCrawl';
import { useDatasetCollectionStore } from '../store';
import type { DatasetDomainKey } from '../types';

const { Text } = Typography;

const STATUS_META: Record<string, { color: string; text: string }> = {
  pending: { color: 'default', text: '等待' },
  running: { color: 'processing', text: '采集中' },
  completed: { color: 'success', text: '完成' },
  failed: { color: 'error', text: '失败' },
  cancelled: { color: 'warning', text: '已取消' },
};

const LOG_COLOR: Record<string, string> = {
  info: 'rgba(0,0,0,0.65)',
  success: '#52c41a',
  error: '#ff4d4f',
  warning: '#faad14',
};

interface Props {
  domain: DatasetDomainKey;
}

const CrawlProgressCard: React.FC<Props> = ({ domain }) => {
  const store = useDatasetCollectionStore();
  const run = store.getRun(domain);
  const { cancelCrawl, isRunning } = useDatasetCrawl(domain);

  const stages = Object.values(run.stageProgress);
  const finished = stages.filter((s) => s.status !== 'pending' && s.status !== 'running').length;
  const percent = stages.length > 0 ? Math.round((finished / stages.length) * 100) : 0;

  const totalDownloaded = run.files.filter((f) => !f.isExisting).length;
  const totalExisting = run.files.filter((f) => f.isExisting).length;
  const sumFailed = stages.reduce((acc, s) => acc + (s.failed || 0), 0);

  const neverRan = !run.taskId && run.logs.length === 0 && !run.summary && !run.error;

  return (
    <Card
      title="采集进度"
      size="small"
      extra={
        isRunning ? (
          <Button danger size="small" icon={<StopOutlined />} onClick={() => void cancelCrawl()}>
            取消任务
          </Button>
        ) : undefined
      }
    >
      {neverRan ? (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="尚未开始采集任务" style={{ margin: '8px 0' }} />
      ) : (
        <>
          <Progress
            percent={percent}
            status={isRunning ? 'active' : run.error ? 'exception' : 'success'}
            size="small"
            format={() => `${finished}/${stages.length || 0} 子阶段`}
          />

          <Space size={[16, 8]} wrap style={{ margin: '4px 0 12px' }}>
            <Text type="secondary" style={{ fontSize: 12 }}>
              新下载 <Text strong>{totalDownloaded}</Text>
            </Text>
            <Text type="secondary" style={{ fontSize: 12 }}>
              已存在跳过 <Text strong>{totalExisting}</Text>
            </Text>
            {sumFailed > 0 && (
              <Text type="secondary" style={{ fontSize: 12 }}>
                失败条目 <Text strong type="danger">{sumFailed}</Text>
              </Text>
            )}
          </Space>

          {stages.length > 0 && (
            <div style={{ marginBottom: 12 }}>
              {stages.map((s) => {
                const meta = STATUS_META[s.status] || STATUS_META.pending;
                return (
                  <div
                    key={s.source}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 8,
                      padding: '4px 0',
                      borderBottom: '1px dashed #f0f0f0',
                      flexWrap: 'wrap',
                    }}
                  >
                    <Tag color={meta.color} style={{ marginRight: 0 }}>
                      {meta.text}
                    </Tag>
                    <Text strong style={{ fontSize: 13 }}>
                      {s.sourceLabel || s.source}
                    </Text>
                    {s.totalPages > 0 && (
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        第 {s.page || 0}/{s.totalPages} 页
                      </Text>
                    )}
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      下载 {s.downloaded} · 跳过 {s.skipped} · 匹配 {s.matched}
                      {s.scanned > 0 && ` · 扫描 ${s.scanned}`}
                    </Text>
                    {s.message && (
                      <Text
                        type={s.status === 'failed' ? 'danger' : 'secondary'}
                        ellipsis={{ tooltip: s.message }}
                        style={{ fontSize: 12, flex: 1, minWidth: 120 }}
                      >
                        {s.message}
                      </Text>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {run.error && !isRunning && (
            <Alert
              type="error"
              showIcon
              style={{ marginBottom: 12 }}
              message="采集失败"
              description={<Text type="danger" style={{ fontSize: 12 }}>{run.error}</Text>}
            />
          )}

          {run.summary && !isRunning && (
            <Alert
              type={run.summary.status === 'failed' ? 'error' : 'success'}
              showIcon
              style={{ marginBottom: 12 }}
              message={
                run.summary.status === 'failed'
                  ? '任务失败'
                  : `任务完成：新下载 ${run.summary.totalFilesDownloaded} 个，跳过已存在 ${run.summary.totalFilesSkipped} 个`
              }
              description={
                run.summary.sourceResults.length > 0 && (
                  <Space size={[8, 4]} wrap>
                    {run.summary.sourceResults.map((r) => (
                      <Text
                        key={r.source}
                        style={{ fontSize: 12 }}
                        type={r.status === 'failed' ? 'danger' : 'secondary'}
                      >
                        {r.sourceLabel || r.source}: {r.status === 'failed' ? `失败（${r.error || '未知错误'}）` : `${r.fileCount ?? r.downloaded ?? 0} 文件`}
                      </Text>
                    ))}
                  </Space>
                )
              }
            />
          )}

          {run.logs.length > 0 && (
            <div
              style={{
                maxHeight: 220,
                overflowY: 'auto',
                background: '#fafafa',
                border: '1px solid #f0f0f0',
                borderRadius: 6,
                padding: '8px 10px',
                fontSize: 12,
                fontFamily: 'monospace',
                lineHeight: '20px',
              }}
            >
              {run.logs.map((log, idx) => (
                <div key={`${log.time}-${idx}`} style={{ display: 'flex', gap: 8 }}>
                  <Text type="secondary" style={{ fontSize: 12, flexShrink: 0 }}>
                    {log.time}
                  </Text>
                  <span style={{ color: LOG_COLOR[log.level] || LOG_COLOR.info, wordBreak: 'break-all' }}>
                    {log.source ? `[${log.source}] ` : ''}
                    {log.message}
                  </span>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </Card>
  );
};

export default CrawlProgressCard;
