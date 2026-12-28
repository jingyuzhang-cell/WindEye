/**
 * 1.4 特征知识库 — 五大风险域统计表
 *
 * 展示特征层 RiskFactor / RiskFeature 在五个主要风险域下的
 * 违规类型数、节点数、特征类型数、特征节点数（含合计行）。
 */
import { PageContainer } from '@ant-design/pro-components';
import { Card, message, Table, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import React, { useCallback, useEffect, useState } from 'react';

import {
  type FeatureKbDomainRow,
  type FeatureKbStats,
  getFeatureKbStats,
} from '@/api/knowledgeGraph';

const { Text } = Typography;

const LAYER_DESCRIPTION =
  '特征层是事理知识图谱四层结构（主体层、事件层、特征层、法规层）之一，' +
  '通过 RiskFactor（风险因子）与 RiskFeature（风险特征）两类节点刻画资本市场违规行为的风险模式：' +
  '每个节点携带 risk_domain（风险域）、violation_type / feature_type（违规类型 / 特征类型）、keywords 等属性，' +
  '并以"触发"关系关联事件层、以"映射法规"关系关联法规层。下表按五大风险域统计特征层的违规类型与节点规模。';

const formatNumber = (value: number) => value.toLocaleString('zh-Hans-CN');

const columns: ColumnsType<FeatureKbDomainRow> = [
  {
    title: '风险域（risk_domain）',
    dataIndex: 'risk_domain',
    render: (value: string) => <Text strong>{value}</Text>,
  },
  {
    title: '违规类型数量（violation_type）',
    dataIndex: 'violation_types',
    align: 'right',
    render: formatNumber,
  },
  {
    title: '风险因子节点数（RiskFactor）',
    dataIndex: 'factor_nodes',
    align: 'right',
    render: formatNumber,
  },
  {
    title: '风险特征种数（feature_type）',
    dataIndex: 'feature_types',
    align: 'right',
    render: formatNumber,
  },
  {
    title: '风险特征节点数（RiskFeature）',
    dataIndex: 'feature_nodes',
    align: 'right',
    render: formatNumber,
  },
];

const FeatureKbPage: React.FC = () => {
  const [stats, setStats] = useState<FeatureKbStats | null>(null);
  const [loading, setLoading] = useState(false);

  const loadStats = useCallback(async () => {
    setLoading(true);
    try {
      setStats(await getFeatureKbStats());
    } catch (error) {
      message.error(
        error instanceof Error ? error.message : '特征知识库数据加载失败',
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadStats();
  }, [loadStats]);

  return (
    <PageContainer header={{ title: '特征知识库' }}>
      <Card loading={loading && !stats}>
        <Typography.Paragraph style={{ marginBottom: 16 }}>
          {LAYER_DESCRIPTION}
        </Typography.Paragraph>
        <Table<FeatureKbDomainRow>
          columns={columns}
          dataSource={stats?.domains ?? []}
          rowKey="risk_domain"
          size="middle"
          pagination={false}
          loading={loading}
          summary={() => {
            const totals = stats?.totals;
            if (!totals) return null;
            return (
              <Table.Summary.Row>
                <Table.Summary.Cell index={0}>
                  <Text strong>合计</Text>
                </Table.Summary.Cell>
                <Table.Summary.Cell index={1} align="right">
                  <Text strong>{formatNumber(totals.violation_types)}</Text>
                </Table.Summary.Cell>
                <Table.Summary.Cell index={2} align="right">
                  <Text strong>{formatNumber(totals.factor_nodes)}</Text>
                </Table.Summary.Cell>
                <Table.Summary.Cell index={3} align="right">
                  <Text strong>{formatNumber(totals.feature_types)}</Text>
                </Table.Summary.Cell>
                <Table.Summary.Cell index={4} align="right">
                  <Text strong>{formatNumber(totals.feature_nodes)}</Text>
                </Table.Summary.Cell>
              </Table.Summary.Row>
            );
          }}
        />
      </Card>
    </PageContainer>
  );
};

export default FeatureKbPage;
