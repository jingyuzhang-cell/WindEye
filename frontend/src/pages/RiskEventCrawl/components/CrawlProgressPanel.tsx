import { Badge, Card, Col, Progress, Row, Space, Statistic, Tag } from 'antd';
import {
  CheckCircleOutlined,
  CloseCircleOutlined,
  LoadingOutlined,
  ClockCircleOutlined,
  DownloadOutlined,
  FileSearchOutlined,
} from '@ant-design/icons';
import type { SourceProgress } from '../store/riskEventCrawlStore';

const STATUS_CONFIG: Record<string, { color: string; icon: React.ReactNode; label: string }> = {
  pending: { color: 'default', icon: <ClockCircleOutlined />, label: '等待中' },
  running: { color: 'processing', icon: <LoadingOutlined />, label: '采集中' },
  completed: { color: 'success', icon: <CheckCircleOutlined />, label: '完成' },
  failed: { color: 'error', icon: <CloseCircleOutlined />, label: '失败' },
  cancelled: { color: 'warning', icon: <CloseCircleOutlined />, label: '已取消' },
};

interface Props {
  sourceProgress: Record<string, SourceProgress>;
  totalDownloaded: number;
  totalFiles: number;
  isRunning: boolean;
}

function SourceCard({ progress }: { progress: SourceProgress }) {
  const cfg = STATUS_CONFIG[progress.status] || STATUS_CONFIG.pending;

  return (
    <Card
      size="small"
      title={
        <Space>
          <Badge status={cfg.color as any} />
          <span>{progress.sourceLabel}</span>
          <Tag color={cfg.color}>{cfg.label}</Tag>
        </Space>
      }
      style={{ height: '100%' }}
    >
      {progress.status === 'pending' ? (
        <div style={{ color: '#999', padding: '12px 0', textAlign: 'center' }}>等待启动...</div>
      ) : (
        <>
          <Row gutter={[8, 8]}>
            <Col span={8}>
              <Statistic
                title="已扫描"
                value={progress.scanned}
                prefix={<FileSearchOutlined />}
                valueStyle={{ fontSize: 16 }}
              />
            </Col>
            <Col span={8}>
              <Statistic
                title="已匹配"
                value={progress.matched}
                valueStyle={{ fontSize: 16, color: '#1890ff' }}
              />
            </Col>
            <Col span={8}>
              <Statistic
                title="已下载"
                value={progress.downloaded}
                prefix={<DownloadOutlined />}
                valueStyle={{ fontSize: 16, color: '#52c41a' }}
              />
            </Col>
          </Row>
          {progress.totalPages > 0 && (
            <div style={{ marginTop: 8, fontSize: 12, color: '#888' }}>
              页码: {progress.page} / {progress.totalPages}
            </div>
          )}
          {progress.message && (
            <div style={{ marginTop: 4, fontSize: 12, color: '#666' }}>{progress.message}</div>
          )}
        </>
      )}
    </Card>
  );
}

export default function CrawlProgressPanel({ sourceProgress, totalDownloaded, totalFiles, isRunning }: Props) {
  const sources = Object.values(sourceProgress);
  const overallPercent =
    sources.length === 0
      ? 0
      : sources.every((s) => s.status === 'completed')
        ? 100
        : Math.round(
            (sources.filter((s) => s.status === 'completed' || s.status === 'failed').length /
              sources.length) *
              100,
          );

  return (
    <Card title="采集进度" style={{ marginBottom: 16 }}>
      {/* Overall progress */}
      <div style={{ marginBottom: 16 }}>
        <Space style={{ marginBottom: 8 }}>
          <span style={{ fontWeight: 500 }}>总进度</span>
          <Progress
            percent={overallPercent}
            status={isRunning ? 'active' : overallPercent === 100 ? 'success' : 'normal'}
            style={{ flex: 1, minWidth: 200 }}
          />
          <span style={{ color: '#888', fontSize: 13 }}>
            {totalDownloaded} / {totalFiles > 0 ? totalFiles : '?'} 文件
          </span>
        </Space>
      </div>

      {/* Per-source cards */}
      <Row gutter={[12, 12]}>
        {sources.map((prog) => (
          <Col key={prog.source} xs={24} sm={12} md={8}>
            <SourceCard progress={prog} />
          </Col>
        ))}
        {sources.length === 0 && (
          <Col span={24}>
            <div style={{ textAlign: 'center', color: '#999', padding: 24 }}>
              暂无进度数据
            </div>
          </Col>
        )}
      </Row>
    </Card>
  );
}
