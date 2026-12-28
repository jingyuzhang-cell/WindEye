import { PageContainer, ProCard } from '@ant-design/pro-components';
import { Alert, Col, Empty, Row, Statistic, Table, Tabs } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import React from 'react';
import FeaturePlaceholder from '@/components/FeaturePlaceholder';

const LEVEL_CARDS = [
  { level: 'Ⅰ级', label: '低风险', color: '#52c41a' },
  { level: 'Ⅱ级', label: '一般风险', color: '#1677ff' },
  { level: 'Ⅲ级', label: '较高风险', color: '#fa8c16' },
  { level: 'Ⅳ级', label: '高风险', color: '#f5222d' },
];

interface TierRow {
  key: string;
  subject: string;
  inherentRisk: string;
  dynamicSignal: string;
  currentLevel: string;
  previousLevel: string;
  status: string;
}

interface ChangeRow {
  key: string;
  subject: string;
  changedAt: string;
  fromLevel: string;
  toLevel: string;
  reason: string;
}

const tierColumns: ColumnsType<TierRow> = [
  { title: '主体', dataIndex: 'subject', width: 180 },
  { title: '固有风险', dataIndex: 'inherentRisk', width: 110 },
  { title: '动态信号', dataIndex: 'dynamicSignal', width: 110 },
  { title: '当前监管级别', dataIndex: 'currentLevel', width: 130 },
  { title: '上期级别', dataIndex: 'previousLevel', width: 110 },
  { title: '状态', dataIndex: 'status', width: 100 },
];

const changeColumns: ColumnsType<ChangeRow> = [
  { title: '主体', dataIndex: 'subject', width: 180 },
  { title: '变更时间', dataIndex: 'changedAt', width: 180 },
  { title: '原级别', dataIndex: 'fromLevel', width: 110 },
  { title: '新级别', dataIndex: 'toLevel', width: 110 },
  { title: '变更原因', dataIndex: 'reason' },
];

/**
 * 2.3 分级动态监管
 * 结构：顶部四级状态卡 + [监管状态总览 | 主体分级 | 等级变更记录]。
 * 后端分级监管 API 尚未接入：页面仅搭建结构，不展示任何模拟数据。
 */
const TieredSupervisionPage: React.FC = () => {
  const items = [
    {
      key: 'overview',
      label: '监管状态总览',
      children: (
        <ProCard>
          <Empty
            style={{ padding: 48 }}
            description="级别分布与监管状态趋势待后端接入后展示"
          />
        </ProCard>
      ),
    },
    {
      key: 'tiers',
      label: '主体分级',
      children: (
        <Table<TierRow>
          rowKey="key"
          columns={tierColumns}
          dataSource={[]}
          locale={{
            emptyText: '暂无主体分级数据，待后端分级 API 接入后展示。',
          }}
          pagination={false}
        />
      ),
    },
    {
      key: 'changes',
      label: '等级变更记录',
      children: (
        <Table<ChangeRow>
          rowKey="key"
          columns={changeColumns}
          dataSource={[]}
          locale={{
            emptyText: '暂无等级变更记录，待后端分级 API 接入后展示。',
          }}
          pagination={false}
        />
      ),
    },
  ];

  return (
    <PageContainer title="分级动态监管">
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="分级动态监管后端 API 尚未接入，以下为页面结构预览，未展示任何模拟数据。"
      />
      <Row gutter={16} style={{ marginBottom: 16 }}>
        {LEVEL_CARDS.map((card) => (
          <Col key={card.level} xs={12} sm={6}>
            <ProCard size="small" style={{ borderTop: `3px solid ${card.color}` }}>
              <Statistic title={`${card.level} ${card.label}`} value="—" />
            </ProCard>
          </Col>
        ))}
      </Row>
      <Tabs items={items} />
      <div style={{ marginTop: 16 }}>
        <FeaturePlaceholder
          title="分级动态监管"
          description={
            '依据分级规则与动态风险信号对监管主体进行分级，支持级别动态调整与历史追溯。'
          }
          plannedCapabilities={[
            '分级规则配置',
            '主体分级结果',
            '级别动态调整',
            '等级变更历史',
          ]}
        />
      </div>
    </PageContainer>
  );
};

export default TieredSupervisionPage;
