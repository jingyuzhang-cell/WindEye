import { PageContainer } from '@ant-design/pro-components';
import { Alert, Tabs, Typography } from 'antd';
import React, { useEffect } from 'react';

import { DATASET_DOMAIN_ORDER, DOMAIN_LABELS } from './constants';
import DomainCrawlTab from './components/DomainCrawlTab';
import { useDatasetCollectionStore } from './store';

const { Text } = Typography;

/**
 * 3.2 多领域数据采集
 *
 * 四个数据域（新闻舆情 / 风险事件 / 投研投顾 / 法律法规）各自一个 Tab：
 * - 前三个域：爬虫采集（SSE 实时进度）+ 手动导入
 * - 法律法规：仅手动导入
 * 采集/导入的文件落入 backend/data/dataset_sources/ 下各域源文件夹。
 */
const DataCollectionPage: React.FC = () => {
  const metaError = useDatasetCollectionStore((s) => s.domainsMeta.error);
  const loadDomains = useDatasetCollectionStore((s) => s.loadDomains);

  useEffect(() => {
    void loadDomains();
  }, [loadDomains]);

  return (
    <PageContainer title="多领域数据采集" subTitle="四类数据源文件采集：爬虫抓取 + 手动导入，文件按域归档">
      {metaError && (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 16 }}
          message="后端元数据加载失败"
          description={<Text type="danger">{metaError}（请确认后端服务已运行并已重启到最新代码）</Text>}
        />
      )}

      <Tabs
        defaultActiveKey="news_sentiment"
        items={DATASET_DOMAIN_ORDER.map((key) => ({
          key,
          label: DOMAIN_LABELS[key],
          children: <DomainCrawlTab domain={key} />,
        }))}
      />
    </PageContainer>
  );
};

export default DataCollectionPage;
