/**
 * 域配置信息卡 — 四域提示词配置摘要（Collapse）
 *
 * 展示 GET /domains 返回的各域流水线参数：业务名 / 轮次 / 每块生成数 /
 * 认知深度维度数 / Critic 阈值 / 11 策略清单 / 角色设定预览 / 样本与语料统计。
 */

import { Card, Collapse, Descriptions, Space, Tag, Typography } from 'antd';
import React from 'react';

import { DOMAIN_LABELS, DOMAIN_ORDER } from '../constants';
import { useInstructionPipelineStore } from '../store';

const { Text, Paragraph } = Typography;

const DomainInfoCard: React.FC = () => {
  const domains = useInstructionPipelineStore((s) => s.domainsMeta.data);

  return (
    <Card title="四域提示词配置" size="small">
      <Collapse
        ghost
        size="small"
        defaultActiveKey={['risk_event']}
        items={DOMAIN_ORDER.map((key) => {
          const info = domains.find((d) => d.key === key);
          if (!info) {
            return { key, label: DOMAIN_LABELS[key], children: <Text type="secondary">配置加载中…</Text> };
          }
          return {
            key,
            label: (
              <Space size={6}>
                <Text strong>{DOMAIN_LABELS[key]}</Text>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  {info.sampleStats.total} 样本 · {info.fileCount} 语料
                </Text>
              </Space>
            ),
            children: (
              <Space direction="vertical" size={6} style={{ width: '100%' }}>
                <Descriptions size="small" column={2} style={{ marginBottom: 0 }}>
                  <Descriptions.Item label="业务域">{info.domainName || '—'}</Descriptions.Item>
                  <Descriptions.Item label="Critic 阈值">{info.criticThreshold}</Descriptions.Item>
                  <Descriptions.Item label="每块轮次">{info.roundsPerChunk}</Descriptions.Item>
                  <Descriptions.Item label="每块生成数">{info.generationsPerChunk}</Descriptions.Item>
                  <Descriptions.Item label="认知深度维度">{info.depthCount} 层</Descriptions.Item>
                  <Descriptions.Item label="并发">{info.maxConcurrentRequests} 请求 / {info.maxConcurrentChunks} 分块</Descriptions.Item>
                </Descriptions>
                <div>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    增强策略（{info.strategies.length}）：
                  </Text>
                  <Space size={4} wrap style={{ marginTop: 4 }}>
                    {info.strategies.map((s) => (
                      <Tag key={s} style={{ marginRight: 0 }}>
                        {info.strategyLabels[s] ?? s}
                      </Tag>
                    ))}
                  </Space>
                </div>
                <div>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    角色设定预览：
                  </Text>
                  <Paragraph style={{ marginBottom: 0, fontSize: 12 }} ellipsis={{ rows: 3, expandable: true, symbol: '展开' }}>
                    {info.rolePreview}
                  </Paragraph>
                </div>
              </Space>
            ),
          };
        })}
      />
    </Card>
  );
};

export default DomainInfoCard;
