/**
 * 单域采集 Tab — 布局组装
 *
 * 左（lg 16）：采集配置（有爬虫的域）→ 采集进度（有爬虫的域）→ 手动导入 → 源文件表
 * 右（lg 8）：数据域说明
 *
 * 挂载时若文件列表未加载过则拉取；任务完成 / 上传成功由 store 层统一触发刷新。
 */

import { Card, Col, Row } from 'antd';
import React, { useEffect } from 'react';

import { useDatasetCollectionStore } from '../store';
import type { DatasetDomainKey } from '../types';
import CrawlerConfigCard from './CrawlerConfigCard';
import CrawlProgressCard from './CrawlProgressCard';
import DomainInfoCard from './DomainInfoCard';
import ManualImportCard from './ManualImportCard';
import SourceFileTable from './SourceFileTable';

interface Props {
  domain: DatasetDomainKey;
}

const DomainCrawlTab: React.FC<Props> = ({ domain }) => {
  const meta = useDatasetCollectionStore((s) => s.domainsMeta);
  const fileListLoaded = useDatasetCollectionStore((s) => !!s.fileLists[domain]?.data);
  const refreshFileList = useDatasetCollectionStore((s) => s.refreshFileList);

  const info = meta.data.find((d) => d.key === domain);
  const hasCrawler = info?.hasCrawler ?? domain !== 'regulation';
  const allowedSuffixes = info?.allowedSuffixes ?? ['.pdf', '.txt', '.md', '.docx'];
  const domainLabel = info?.label ?? domain;

  useEffect(() => {
    if (!fileListLoaded) {
      void refreshFileList(domain);
    }
  }, [domain, fileListLoaded, refreshFileList]);

  return (
    <Row gutter={[16, 16]}>
      <Col xs={24} lg={16}>
        {hasCrawler && (
          <Card title={`爬虫采集配置 — ${info?.crawlerLabel ?? ''}`} size="small" style={{ marginBottom: 16 }}>
            <CrawlerConfigCard
              domain={domain}
              crawlerLabel={info?.crawlerLabel ?? '爬虫'}
              investSources={meta.investSources}
              riskEventSources={meta.riskEventSources}
            />
          </Card>
        )}

        {hasCrawler && (
          <div style={{ marginBottom: 16 }}>
            <CrawlProgressCard domain={domain} />
          </div>
        )}

        <div style={{ marginBottom: 16 }}>
          <ManualImportCard domain={domain} domainLabel={domainLabel} allowedSuffixes={allowedSuffixes} />
        </div>

        <SourceFileTable domain={domain} />
      </Col>

      <Col xs={24} lg={8}>
        <DomainInfoCard domain={domain} />
      </Col>
    </Row>
  );
};

export default DomainCrawlTab;
