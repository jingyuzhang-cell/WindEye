import { PageContainer, ProCard } from '@ant-design/pro-components';
import {
  Alert,
  App,
  Button,
  Checkbox,
  Col,
  Form,
  Input,
  InputNumber,
  Row,
  Space,
  Statistic,
  Table,
  Tabs,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import React, { useRef, useState } from 'react';
import { samplingApi, type MixedSamplingResponse } from '@/api/governanceList';
import SamplingConfirmModal, { type ConfirmSampleRow } from '../SupervisionList/SamplingConfirmModal';

/** 分级状态卡（黑名单 · 分级动态监管抽样） */
const LEVEL_CARDS = [
  { level: 'Ⅰ级', label: '低风险', color: '#52c41a' },
  { level: 'Ⅱ级', label: '一般风险', color: '#1677ff' },
  { level: 'Ⅲ级', label: '较高风险', color: '#fa8c16' },
  { level: 'Ⅳ级', label: '高风险', color: '#f5222d' },
];

interface BlacklistRow {
  key: string;
  subject: string;
  level: string;
  riskScore: string;
  reason: string;
  source: string;
}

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

const blacklistColumns: ColumnsType<BlacklistRow> = [
  { title: '主体', dataIndex: 'subject', width: 180 },
  { title: '监管级别', dataIndex: 'level', width: 110 },
  { title: '风险评分', dataIndex: 'riskScore', width: 110 },
  { title: '纳入原因', dataIndex: 'reason' },
  { title: '来源', dataIndex: 'source', width: 110 },
  {
    title: '操作',
    key: 'action',
    width: 100,
    render: () => (
      <Button size="small" type="link" disabled>
        查看
      </Button>
    ),
  },
];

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
 * 2.3 监管名单维护（由「分级动态监管」与「动态随机抽样」合并）
 * - 黑名单：分级动态监管方法抽样（四级状态卡 + 分级规则 + 黑名单列表）
 * - 白名单：动态随机抽样方法（PPS 抽样配置 + 候选样本库 + 抽样结果）
 * 后端名单/抽样 API 尚未接入：仅搭建结构，不展示任何模拟数据。
 */
const WatchlistPage: React.FC = () => {
  const { message } = App.useApp();
  const [blacklistForm] = Form.useForm();
  const [whitelistForm] = Form.useForm();
  const [previewLoading, setPreviewLoading] = useState(false);
  const [confirmLoading, setConfirmLoading] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [preview, setPreview] = useState<MixedSamplingResponse | null>(null);
  const lastParamsRef = useRef<Record<string, any>>({});

  /** 抽样预览（dry-run）→ 打开确认弹窗 */
  const runPreview = async (params: Record<string, any>) => {
    setPreviewLoading(true);
    try {
      lastParamsRef.current = params;
      const resp = await samplingApi.previewMixed(params);
      if (!resp?.success) {
        message.error(resp?.error || '抽样预览失败');
        return;
      }
      setPreview(resp);
      setModalOpen(true);
    } catch (err: any) {
      message.error(`抽样预览失败：${err?.message || err}`);
    } finally {
      setPreviewLoading(false);
    }
  };

  /** 黑名单「执行分级抽样」：默认分级比例（可复现种子） */
  const handleBlacklistSample = () => {
    void runPreview({
      blacklist: { level_ratio: { 1: 0.1, 2: 0.2, 3: 0.4, 4: 0.8 }, seed: 202609 },
      whitelist: { ratio: 0, min_coverage_ratio: 0 },
    });
  };

  /** 白名单「开始抽样」：PPS 比例 + 保底覆盖率 */
  const handleWhitelistSample = () => {
    const values = whitelistForm.getFieldsValue();
    void runPreview({
      blacklist: { level_ratio: {} },
      whitelist: {
        ratio: Number(values.ratio ?? 0) / 100,
        min_coverage_ratio: Number(values.coverage ?? 0) / 100,
        seed: values.seed ?? null,
      },
    });
  };

  /** 确认导入：剔除后的最终样本覆盖刷新样本库（按来源分区） */
  const handleConfirmImport = async (rows: ConfirmSampleRow[]) => {
    setConfirmLoading(true);
    try {
      const params = lastParamsRef.current || {};
      const resp = await samplingApi.confirmMixed({
        items: rows.map((r) => ({
          subject_name: r.subject_name,
          subject_id: r.subject_id ?? null,
          subject_type: r.subject_type ?? null,
          source_type: r.source_type ?? 'black',
          risk_level: r.risk_level ?? null,
          weight: r.weight ?? null,
          sample_reason: r.selected_reason ?? null,
        })),
        black_level_ratio: params.blacklist?.level_ratio ?? null,
        white_ratio: params.whitelist?.ratio ?? 0,
        white_min_coverage: params.whitelist?.min_coverage_ratio ?? 0,
        seed: params.whitelist?.seed ?? null,
      });
      if (!resp?.success) {
        message.error(resp?.error || '导入样本库失败');
        return;
      }
      message.success(
        `已导入样本库：黑名单 ${resp.black_count} 个、白名单 ${resp.white_count} 个`,
      );
      setModalOpen(false);
      setPreview(null);
    } catch (err: any) {
      message.error(`导入样本库失败：${err?.message || err}`);
    } finally {
      setConfirmLoading(false);
    }
  };

  const items = [
    {
      key: 'blacklist',
      label: '黑名单 · 分级动态监管抽样',
      children: (
        <>
          <Row gutter={16} style={{ marginBottom: 16 }}>
            {LEVEL_CARDS.map((card) => (
              <Col key={card.level} xs={12} sm={6}>
                <ProCard
                  size="small"
                  style={{ borderTop: `3px solid ${card.color}`, marginBottom: 8 }}
                >
                  <Statistic title={`${card.level} ${card.label}`} value="—" />
                </ProCard>
              </Col>
            ))}
          </Row>
          <ProCard title="分级规则配置" size="small" style={{ marginBottom: 16 }}>
            <Form
              form={blacklistForm}
              labelCol={{ span: 6 }}
              wrapperCol={{ span: 12 }}
              style={{ maxWidth: 720 }}
            >
              <Form.Item label="Ⅳ级（高风险）阈值" name="threshold4">
                <InputNumber min={0} max={1} step={0.01} style={{ width: 160 }} />
              </Form.Item>
              <Form.Item label="Ⅲ级（较高风险）阈值" name="threshold3">
                <InputNumber min={0} max={1} step={0.01} style={{ width: 160 }} />
              </Form.Item>
              <Form.Item label="Ⅱ级（一般风险）阈值" name="threshold2">
                <InputNumber min={0} max={1} step={0.01} style={{ width: 160 }} />
              </Form.Item>
              <Form.Item wrapperCol={{ offset: 6, span: 12 }}>
                <Button type="primary" loading={previewLoading} onClick={handleBlacklistSample}>
                  执行分级抽样
                </Button>
              </Form.Item>
            </Form>
            <Alert
              type="info"
              showIcon
              message="点击「执行分级抽样」将按默认分级比例（Ⅰ级 10% / Ⅱ级 20% / Ⅲ级 40% / Ⅳ级 80%）生成候选，弹出确认弹窗后剔除并导入样本库。"
            />
          </ProCard>
          <Table<BlacklistRow>
            rowKey="key"
            columns={blacklistColumns}
            dataSource={[]}
            locale={{
              emptyText: '暂无黑名单数据，待后端分级抽样名单 API 接入后展示。',
            }}
            pagination={false}
          />
        </>
      ),
    },
    {
      key: 'whitelist',
      label: '白名单 · 动态随机抽样',
      children: (
        <>
          <ProCard title="抽样配置" size="small" style={{ marginBottom: 16 }}>
            <Form
              form={whitelistForm}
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
              <Form.Item label="抽取比例" name="ratio">
                <InputNumber min={0} max={100} addonAfter="%" style={{ width: 160 }} placeholder="10" />
              </Form.Item>
              <Form.Item label="最低随机覆盖率" name="coverage">
                <InputNumber min={0} max={100} addonAfter="%" style={{ width: 160 }} />
              </Form.Item>
              <Form.Item label="随机种子" name="seed">
                <InputNumber style={{ width: 160 }} placeholder="202609" />
              </Form.Item>
              <Form.Item wrapperCol={{ offset: 6, span: 12 }}>
                <Button type="primary" loading={previewLoading} onClick={handleWhitelistSample}>
                  开始抽样
                </Button>
              </Form.Item>
            </Form>
            <Alert
              type="info"
              showIcon
              message="点击「开始抽样」按 PPS（分层建库—风险加权—保底随机）生成候选，弹出确认弹窗后剔除并导入样本库。"
            />
          </ProCard>
          <ProCard title="候选样本库" size="small" style={{ marginBottom: 16 }}>
            <Table<CandidateRow>
              rowKey="key"
              columns={candidateColumns}
              dataSource={[]}
              locale={{
                emptyText: '暂无候选样本，待后端样本库 API 接入后展示。',
              }}
              pagination={false}
            />
          </ProCard>
          <ProCard title="抽样结果" size="small">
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
          </ProCard>
        </>
      ),
    },
  ];

  return (
    <PageContainer title="监管名单维护">
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="黑名单采用分级动态监管抽样，白名单采用动态随机抽样（PPS）。执行抽样后先展示确认弹窗，可剔除样本后再导入样本库。"
      />
      <Tabs items={items} />
      <SamplingConfirmModal
        open={modalOpen}
        preview={preview}
        loading={confirmLoading}
        onCancel={() => {
          setModalOpen(false);
          setPreview(null);
        }}
        onConfirm={(rows) => void handleConfirmImport(rows)}
      />
    </PageContainer>
  );
};

export default WatchlistPage;
