import { Button, Col, Row, Space, Typography } from 'antd';
import { ThunderboltOutlined, StopOutlined, ReloadOutlined } from '@ant-design/icons';
import { useRiskEventCrawlStore } from './store/riskEventCrawlStore';
import { useRiskEventCrawl } from './hooks/useRiskEventCrawl';
import CrawlConfigPanel from './components/CrawlConfigPanel';
import CrawlProgressPanel from './components/CrawlProgressPanel';
import CrawlLogPanel from './components/CrawlLogPanel';
import CrawlFileList from './components/CrawlFileList';

const { Text } = Typography;

export default function RiskEventCrawlPage() {
  const store = useRiskEventCrawlStore();
  const { startCrawl, cancelCrawl } = useRiskEventCrawl();

  const handleStart = () => {
    startCrawl(store.config);
  };

  const handleCancel = () => {
    cancelCrawl();
  };

  const handleReset = () => {
    store.reset();
  };

  const totalDownloaded = store.files.filter((f) => !f.isExisting).length;
  const totalFiles = store.files.length;

  return (
    <div style={{ padding: '0 0 24px 0', minHeight: '100vh', background: '#f0f2f5' }}>
      {/* Header */}
      <div
        style={{
          background: '#fff',
          marginBottom: 16,
          borderBottom: '1px solid #f0f0f0',
          padding: '16px 24px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 8,
        }}
      >
        <div>
          <div style={{ fontSize: 20, fontWeight: 600 }}>
            <Space>
              <ThunderboltOutlined />
              <span>风险事件采集工作台</span>
            </Space>
          </div>
          <div style={{ color: 'rgba(0,0,0,0.45)', marginTop: 4 }}>
            采集三大交易所（上交所 / 深交所 / 北交所）风险事件公告，支持并行采集与实时进度
          </div>
        </div>
        <Space>
          {store.isRunning && (
            <Button danger icon={<StopOutlined />} onClick={handleCancel}>
              取消采集
            </Button>
          )}
          {!store.isRunning && store.taskId && (
            <Button icon={<ReloadOutlined />} onClick={handleReset}>
              清空结果
            </Button>
          )}
        </Space>
      </div>

      <Row gutter={[16, 16]} style={{ padding: '0 24px' }}>
        {/* Left: Config + Logs */}
        <Col xs={24} lg={8}>
          <CrawlConfigPanel
            config={store.config}
            isRunning={store.isRunning}
            onChange={store.setConfig}
            onStart={handleStart}
          />
          <CrawlLogPanel logs={store.logs} />
        </Col>

        {/* Right: Progress + Files */}
        <Col xs={24} lg={16}>
          <CrawlProgressPanel
            sourceProgress={store.sourceProgress}
            totalDownloaded={totalDownloaded}
            totalFiles={totalFiles}
            isRunning={store.isRunning}
          />

          {/* Summary after completion */}
          {store.summary && !store.isRunning && (
            <div style={{ marginBottom: 16, padding: '12px 16px', background: '#f6ffed', borderRadius: 6, border: '1px solid #b7eb8f' }}>
              <Space direction="vertical" size={4}>
                <Text strong style={{ color: '#52c41a' }}>采集完成</Text>
                <Text style={{ fontSize: 13 }}>
                  共下载 {store.summary.totalFilesDownloaded} 个文件
                  {store.summary.totalFilesSkipped > 0 && `，跳过 ${store.summary.totalFilesSkipped} 个已存在文件`}
                </Text>
                <Space size={8}>
                  {store.summary.sourceResults.map((r) => (
                    <Text key={r.source} style={{ fontSize: 12 }} type={r.error ? 'danger' : 'secondary'}>
                      {r.sourceLabel}: {r.error ? `失败(${r.error})` : `${r.fileCount} 文件`}
                    </Text>
                  ))}
                </Space>
              </Space>
            </div>
          )}

          {/* Error display */}
          {store.error && !store.isRunning && (
            <div style={{ marginBottom: 16, padding: '12px 16px', background: '#fff2f0', borderRadius: 6, border: '1px solid #ffccc7' }}>
              <Text type="danger" strong>采集失败</Text>
              <br />
              <Text type="danger" style={{ fontSize: 13 }}>{store.error}</Text>
            </div>
          )}

          <CrawlFileList files={store.files} />
        </Col>
      </Row>
    </div>
  );
}
