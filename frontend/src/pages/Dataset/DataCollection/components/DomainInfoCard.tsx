/**
 * 数据域说明卡片 — 右栏：域描述 / 爬虫说明 / 允许后缀 / 存储路径 / 文件统计
 */

import { Alert, Card, Descriptions, Space, Spin, Tag, Typography } from 'antd';
import React from 'react';

import { useDatasetCollectionStore } from '../store';
import type { DatasetDomainKey } from '../types';

const { Paragraph, Text } = Typography;

interface Props {
  domain: DatasetDomainKey;
}

const DomainInfoCard: React.FC<Props> = ({ domain }) => {
  const meta = useDatasetCollectionStore((s) => s.domainsMeta);
  const info = meta.data.find((d) => d.key === domain);

  if (meta.loading && !info) {
    return (
      <Card title="数据域说明" size="small">
        <div style={{ textAlign: 'center', padding: 24 }}>
          <Spin />
        </div>
      </Card>
    );
  }

  if (!info) {
    return (
      <Card title="数据域说明" size="small">
        <Alert
          type={meta.error ? 'error' : 'warning'}
          showIcon
          message={meta.error ? '元数据加载失败' : '未获取到该域元数据'}
          description={meta.error || '请检查后端服务是否启动'}
        />
      </Card>
    );
  }

  return (
    <Card title="数据域说明" size="small">
      <Paragraph type="secondary" style={{ marginBottom: 12 }}>
        {info.description}
      </Paragraph>

      <Descriptions column={1} size="small" labelStyle={{ width: 76, fontSize: 12 }} contentStyle={{ fontSize: 12 }}>
        <Descriptions.Item label="采集方式">
          {info.hasCrawler ? (
            <Space direction="vertical" size={2}>
              <Text style={{ fontSize: 12 }}>
                爬虫（{info.crawlerLabel}）+ 手动导入
              </Text>
              <Text type="secondary" style={{ fontSize: 12 }}>
                {info.crawlerNote}
              </Text>
            </Space>
          ) : (
            <Text style={{ fontSize: 12 }}>仅手动导入文件</Text>
          )}
        </Descriptions.Item>
        <Descriptions.Item label="允许格式">
          <Space size={[4, 4]} wrap>
            {info.allowedSuffixes.map((s) => (
              <Tag key={s} style={{ marginRight: 0 }}>
                {s.replace('.', '').toUpperCase()}
              </Tag>
            ))}
          </Space>
        </Descriptions.Item>
        <Descriptions.Item label="子阶段">{info.stageLabel}</Descriptions.Item>
        <Descriptions.Item label="文件统计">
          {info.fileCount} 个 · {info.totalSizeDisplay}
        </Descriptions.Item>
      </Descriptions>

      <div style={{ marginTop: 8 }}>
        <Text type="secondary" style={{ fontSize: 12 }}>
          存储路径
        </Text>
        <Paragraph copyable={{ text: info.storagePath }} style={{ marginBottom: 8 }}>
          <Text code style={{ fontSize: 11, wordBreak: 'break-all' }}>
            {info.storagePath}
          </Text>
        </Paragraph>
      </div>
    </Card>
  );
};

export default DomainInfoCard;
