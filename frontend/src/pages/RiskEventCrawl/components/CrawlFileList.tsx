import { Card, Table, Tag, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import type { CrawlFile } from '../store/riskEventCrawlStore';

const { Text } = Typography;

const SOURCE_LABELS: Record<string, string> = {
  sse: '上交所',
  szse: '深交所',
  bse: '北交所',
};

const SOURCE_COLORS: Record<string, string> = {
  sse: 'blue',
  szse: 'green',
  bse: 'orange',
};

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

const columns: ColumnsType<CrawlFile> = [
  {
    title: '来源',
    dataIndex: 'source',
    key: 'source',
    width: 100,
    render: (source: string) => (
      <Tag color={SOURCE_COLORS[source] || 'default'}>
        {SOURCE_LABELS[source] || source}
      </Tag>
    ),
  },
  {
    title: '文件名',
    dataIndex: 'fileName',
    key: 'fileName',
    ellipsis: true,
    render: (name: string, record: CrawlFile) => (
      <Text
        style={record.isExisting ? { color: '#888' } : undefined}
        title={record.filePath}
      >
        {name}
      </Text>
    ),
  },
  {
    title: '大小',
    dataIndex: 'sizeBytes',
    key: 'sizeBytes',
    width: 100,
    render: (size: number) => formatSize(size),
  },
  {
    title: '状态',
    dataIndex: 'isExisting',
    key: 'isExisting',
    width: 80,
    render: (isExisting: boolean) =>
      isExisting ? (
        <Tag color="default">已存在</Tag>
      ) : (
        <Tag color="success">新下载</Tag>
      ),
  },
  {
    title: '时间',
    dataIndex: 'collectedAt',
    key: 'collectedAt',
    width: 180,
    render: (time: string) => {
      try {
        return new Date(time).toLocaleString();
      } catch {
        return time;
      }
    },
  },
];

interface Props {
  files: CrawlFile[];
}

export default function CrawlFileList({ files }: Props) {
  return (
    <Card
      title={`采集文件 (${files.length})`}
      bodyStyle={{ padding: 0 }}
    >
      <Table
        columns={columns}
        dataSource={files}
        rowKey={(record) => record.filePath}
        size="small"
        pagination={{ pageSize: 20, showSizeChanger: false, showTotal: (total) => `共 ${total} 个文件` }}
        locale={{ emptyText: '暂无采集文件' }}
      />
    </Card>
  );
}
