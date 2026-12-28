import {
  CopyOutlined,
  DownloadOutlined,
  FileTextOutlined,
} from '@ant-design/icons';
import { Button, Empty, Space, Spin, Tag, Typography } from 'antd';
import React from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

import type { QualityReport } from '@/api/knowledgeGraph';

const { Text } = Typography;

interface ReportPanelProps {
  report: QualityReport | null;
  loading: boolean;
  onLoad: () => void;
}

function downloadMarkdown(report: QualityReport) {
  const blob = new Blob([report.markdown], {
    type: 'text/markdown;charset=utf-8',
  });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = `图谱质量评价报告_${report.generated_at.replace(/[: ]/g, '-')}.md`;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}

async function copyMarkdown(report: QualityReport) {
  try {
    await navigator.clipboard.writeText(report.markdown);
  } catch {
    // Fallback for environments without clipboard permission.
    const textarea = document.createElement('textarea');
    textarea.value = report.markdown;
    document.body.appendChild(textarea);
    textarea.select();
    document.execCommand('copy');
    document.body.removeChild(textarea);
  }
}

/**
 * Markdown evaluation report panel — lazily loads the report from the
 * backend on first activation.
 */
const ReportPanel: React.FC<ReportPanelProps> = ({
  report,
  loading,
  onLoad,
}) => {
  if (!report) {
    return (
      <div style={{ textAlign: 'center', padding: '48px 0' }}>
        {loading ? (
          <Spin size="large" tip="正在生成评价报告…">
            <div style={{ height: 120 }} />
          </Spin>
        ) : (
          <Empty description="点击下方按钮，基于当前评价结果生成 Markdown 评价报告">
            <Button type="primary" icon={<FileTextOutlined />} onClick={onLoad}>
              生成评价报告
            </Button>
          </Empty>
        )}
      </div>
    );
  }

  return (
    <div>
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: 8,
          marginBottom: 16,
        }}
      >
        <Space>
          <Tag color="blue">综合评分 {report.total_score}</Tag>
          <Tag color={report.total_score >= 80 ? 'green' : 'orange'}>
            {report.grade}
          </Tag>
          <Text type="secondary" style={{ fontSize: 12 }}>
            生成于 {report.generated_at}
          </Text>
        </Space>
        <Space>
          <Button
            size="small"
            icon={<CopyOutlined />}
            onClick={() => copyMarkdown(report)}
          >
            复制
          </Button>
          <Button
            size="small"
            icon={<DownloadOutlined />}
            onClick={() => downloadMarkdown(report)}
          >
            下载 .md
          </Button>
        </Space>
      </div>
      <div
        style={{
          border: '1px solid #f0f0f0',
          borderRadius: 8,
          padding: '16px 24px',
          background: '#fafafa',
        }}
      >
        <ReactMarkdown
          remarkPlugins={[remarkGfm]}
          components={{
            h1: ({ children }) => (
              <Typography.Title level={4} style={{ marginTop: 8 }}>
                {children}
              </Typography.Title>
            ),
            h2: ({ children }) => (
              <Typography.Title level={5} style={{ marginTop: 20 }}>
                {children}
              </Typography.Title>
            ),
            table: ({ children }) => (
              <table
                style={{
                  borderCollapse: 'collapse',
                  width: '100%',
                  margin: '8px 0 16px',
                }}
              >
                {children}
              </table>
            ),
            th: ({ children }) => (
              <th
                style={{
                  border: '1px solid #d9d9d9',
                  padding: '6px 12px',
                  background: '#fafafa',
                  textAlign: 'left',
                }}
              >
                {children}
              </th>
            ),
            td: ({ children }) => (
              <td
                style={{
                  border: '1px solid #d9d9d9',
                  padding: '6px 12px',
                }}
              >
                {children}
              </td>
            ),
            li: ({ children }) => <li style={{ marginBottom: 4 }}>{children}</li>,
          }}
        >
          {report.markdown}
        </ReactMarkdown>
      </div>
    </div>
  );
};

export default ReportPanel;
