import { Card, Select, Space, Tag, Typography } from 'antd';
import {
  InfoCircleOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import { useState } from 'react';

const { Text } = Typography;

const LEVEL_ICON: Record<string, React.ReactNode> = {
  info: <InfoCircleOutlined style={{ color: '#1890ff' }} />,
  success: <CheckCircleOutlined style={{ color: '#52c41a' }} />,
  error: <CloseCircleOutlined style={{ color: '#ff4d4f' }} />,
  warning: <WarningOutlined style={{ color: '#faad14' }} />,
};

const LEVEL_COLORS: Record<string, string> = {
  info: '#e6f7ff',
  success: '#f6ffed',
  error: '#fff2f0',
  warning: '#fffbe6',
};

const SOURCE_LABELS: Record<string, string> = {
  sse: '上交所',
  szse: '深交所',
  bse: '北交所',
  csrc: '证监会',
};

interface LogEntry {
  time: string;
  level: string;
  message: string;
  source?: string;
}

interface Props {
  logs: LogEntry[];
}

export default function CrawlLogPanel({ logs }: Props) {
  const [levelFilter, setLevelFilter] = useState<string>('all');
  const [sourceFilter, setSourceFilter] = useState<string>('all');

  const filtered = logs.filter((log) => {
    if (levelFilter !== 'all' && log.level !== levelFilter) return false;
    if (sourceFilter !== 'all' && log.source !== sourceFilter) return false;
    return true;
  });

  return (
    <Card
      title="采集日志"
      extra={
        <Space size="small">
          <Select
            size="small"
            value={levelFilter}
            onChange={setLevelFilter}
            style={{ width: 90 }}
            options={[
              { value: 'all', label: '全部级别' },
              { value: 'info', label: '信息' },
              { value: 'success', label: '成功' },
              { value: 'error', label: '错误' },
              { value: 'warning', label: '警告' },
            ]}
          />
          <Select
            size="small"
            value={sourceFilter}
            onChange={setSourceFilter}
            style={{ width: 90 }}
            options={[
              { value: 'all', label: '全部来源' },
              { value: 'sse', label: '上交所' },
              { value: 'szse', label: '深交所' },
              { value: 'bse', label: '北交所' },
              { value: 'csrc', label: '证监会' },
            ]}
          />
        </Space>
      }
      bodyStyle={{ padding: 0, maxHeight: 400, overflow: 'auto' }}
    >
      {filtered.length === 0 ? (
        <div style={{ textAlign: 'center', color: '#999', padding: 24 }}>暂无日志</div>
      ) : (
        filtered.map((log, i) => (
          <div
            key={i}
            style={{
              padding: '6px 16px',
              borderBottom: '1px solid #f0f0f0',
              background: LEVEL_COLORS[log.level] || 'transparent',
              display: 'flex',
              alignItems: 'flex-start',
              gap: 8,
            }}
          >
            <span style={{ marginTop: 2 }}>{LEVEL_ICON[log.level] || null}</span>
            <Text style={{ fontSize: 12, color: '#888', whiteSpace: 'nowrap', minWidth: 65 }}>
              {log.time}
            </Text>
            {log.source && (
              <Tag style={{ fontSize: 11, lineHeight: '18px' }} color="default">
                {SOURCE_LABELS[log.source] || log.source}
              </Tag>
            )}
            <Text style={{ fontSize: 13, flex: 1 }}>{log.message}</Text>
          </div>
        ))
      )}
    </Card>
  );
}
