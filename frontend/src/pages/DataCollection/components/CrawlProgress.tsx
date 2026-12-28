import { Alert, Progress, Statistic } from 'antd';
import React from 'react';
import { useCrawlStore } from '../store/crawlStore';

const CrawlProgress: React.FC = () => {
  const progress = useCrawlStore((s) => s.progress);
  const stage = useCrawlStore((s) => s.stage);
  const stageMessage = useCrawlStore((s) => s.stageMessage);
  const error = useCrawlStore((s) => s.error);
  const totalFilesDownloaded = useCrawlStore((s) => s.totalFilesDownloaded);
  const targetFiles = useCrawlStore((s) => s.targetFiles);
  const isRunning = useCrawlStore((s) => s.isRunning);
  const unlimitedMode = targetFiles === 0;
  const fileProgress = stage === 'completed'
    ? 100
    : stage === 'failed'
    ? progress
    : targetFiles > 0
    ? Math.min(100, Math.round((totalFilesDownloaded / targetFiles) * 100))
    : Math.round(progress);

  return (
    <div>
      <div style={{ textAlign: 'center', marginBottom: 16 }}>
        <Statistic
          title={targetFiles > 0 ? '已采集 / 目标' : '已采集文件'}
          value={targetFiles > 0 ? `${totalFilesDownloaded} / ${targetFiles}` : totalFilesDownloaded}
          valueStyle={{
            fontSize: 28,
            color: error || stage === 'failed' ? '#ff4d4f' : '#1890ff',
          }}
        />
        <Progress
          percent={fileProgress}
          size="small"
          status={error || stage === 'failed' ? 'exception' : stage === 'completed' ? 'success' : 'active'}
          style={{ marginTop: 12 }}
        />
      </div>
      {stage === 'crawling' && unlimitedMode && (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          message="当前为全量采集模式"
          description="限制下载文件数为 0，本次会在所选时间范围内按最大页数继续抓取。"
        />
      )}
      {stage === 'failed' && error && (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 12 }}
          message="采集任务失败"
          description={
            <div>
              <p style={{ marginBottom: 4 }}>{error}</p>
              <p style={{ marginBottom: 0, color: 'var(--ant-color-text-secondary)' }}>
                可能原因：交易所网站连接失败、反爬虫机制拦截、网络问题或所选日期范围内无公告。请稍后重试或联系管理员检查后端日志。
              </p>
            </div>
          }
        />
      )}
      {stage !== 'failed' && stageMessage && (
        <Alert
          type={error ? 'error' : 'info'}
          message={stageMessage}
          style={{ marginBottom: 12 }}
          showIcon
        />
      )}
    </div>
  );
};

export default CrawlProgress;
