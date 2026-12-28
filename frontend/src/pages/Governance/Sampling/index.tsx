import { PageContainer, ProCard } from '@ant-design/pro-components';
import {
  Alert,
  Button,
  Checkbox,
  Form,
  Input,
  InputNumber,
  Space,
  Table,
  Tabs,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import React from 'react';
import FeaturePlaceholder from '@/components/FeaturePlaceholder';

interface CandidateRow {
  key: string;
  subject: string;
  level: string;
  weight: string;
  sampledTimes: string;
  lastChecked: string;
}

interface ResultRow {
  key: string;
  subject: string;
  level: string;
  probability: string;
  selected: string;
  reason: string;
}

const candidateColumns: ColumnsType<CandidateRow> = [
  { title: '主体', dataIndex: 'subject', width: 180 },
  { title: '风险等级', dataIndex: 'level', width: 110 },
  { title: '权重', dataIndex: 'weight', width: 100 },
  { title: '历史抽查次数', dataIndex: 'sampledTimes', width: 130 },
  { title: '最近检查', dataIndex: 'lastChecked', width: 140 },
];

const resultColumns: ColumnsType<ResultRow> = [
  { title: '主体', dataIndex: 'subject', width: 180 },
  { title: '风险等级', dataIndex: 'level', width: 110 },
  { title: '入选概率', dataIndex: 'probability', width: 110 },
  { title: '是否入选', dataIndex: 'selected', width: 100 },
  { title: '抽样原因', dataIndex: 'reason' },
];

/**
 * 2.4 动态随机抽样
 * 结构：[抽样配置 | 候选样本库 | 抽样结果]，候选样本库为 PPS 抽样内部能力。
 * 后端抽样 API 尚未接入：页面仅搭建结构，不展示任何模拟数据。
 */
const SamplingPage: React.FC = () => {
  const [form] = Form.useForm();

  const items = [
    {
      key: 'config',
      label: '抽样配置',
      children: (
        <ProCard>
          <Form
            form={form}
            labelCol={{ span: 6 }}
            wrapperCol={{ span: 12 }}
            style={{ maxWidth: 720 }}
          >
            <Form.Item label="抽样批次" name="batch">
              <Input placeholder="例如：2026年第3季度" allowClear />
            </Form.Item>
            <Form.Item label="监管级别" name="levels">
              <Checkbox.Group options={['Ⅳ级', 'Ⅲ级', 'Ⅱ级', 'Ⅰ级']} />
            </Form.Item>
            <Form.Item label="抽样数量" name="count">
              <InputNumber min={1} style={{ width: 160 }} placeholder="100" />
            </Form.Item>
            <Form.Item label="最低随机覆盖率" name="coverage">
              <InputNumber min={0} max={100} addonAfter="%" style={{ width: 160 }} />
            </Form.Item>
            <Form.Item label="随机种子" name="seed">
              <InputNumber style={{ width: 160 }} placeholder="202609" />
            </Form.Item>
            <Form.Item wrapperCol={{ offset: 6, span: 12 }}>
              <Button type="primary" disabled>
                开始抽样
              </Button>
            </Form.Item>
          </Form>
          <Alert
            type="info"
            showIcon
            message="抽样执行后端尚未接入，「开始抽样」暂不可用。"
          />
        </ProCard>
      ),
    },
    {
      key: 'candidates',
      label: '候选样本库',
      children: (
        <Table<CandidateRow>
          rowKey="key"
          columns={candidateColumns}
          dataSource={[]}
          locale={{
            emptyText: '暂无候选样本，待后端样本库 API 接入后展示。',
          }}
          pagination={false}
        />
      ),
    },
    {
      key: 'results',
      label: '抽样结果',
      children: (
        <>
          <Table<ResultRow>
            rowKey="key"
            columns={resultColumns}
            dataSource={[]}
            locale={{
              emptyText: '暂无抽样结果，待执行抽样后展示。',
            }}
            pagination={false}
          />
          <Space style={{ marginTop: 16 }}>
            <Button disabled>重新抽样</Button>
            <Button disabled>导出名单</Button>
            <Button disabled>生成监管任务</Button>
          </Space>
        </>
      ),
    },
  ];

  return (
    <PageContainer title="动态随机抽样">
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="动态随机抽样后端 API 尚未接入，以下为页面结构预览，未展示任何模拟数据。"
      />
      <Tabs items={items} />
      <div style={{ marginTop: 16 }}>
        <FeaturePlaceholder
          title="动态随机抽样"
          description={
            '基于「分层建库—风险加权—保底随机—动态更新—结果回流」的 PPS 逻辑，' +
            '对监管对象进行动态随机抽样，候选样本库为抽样内部能力。'
          }
          plannedCapabilities={[
            '抽样方案配置',
            '候选样本库维护',
            'PPS 抽样执行',
            '结果导出与监管任务生成',
          ]}
        />
      </div>
    </PageContainer>
  );
};

export default SamplingPage;
