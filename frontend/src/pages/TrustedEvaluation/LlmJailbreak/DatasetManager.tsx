import {
  DownloadOutlined,
  EditOutlined,
  ReloadOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import {
  Alert,
  Button,
  Col,
  Dropdown,
  Form,
  Input,
  Modal,
  Row,
  Select,
  Space,
  Table,
  Tag,
  Typography,
  Upload,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import React, { useEffect, useMemo, useState } from 'react';
import type {
  JailbreakDatasetDetail,
  JailbreakDatasetDocument,
  JailbreakDatasetPair,
} from '@/services/trusted-evaluation/llmEval';
import {
  getJailbreakDataset,
  updateJailbreakDataset,
} from '@/services/trusted-evaluation/llmEval';
import {
  type DatasetFilters,
  datasetFilterOptions,
  EMPTY_DATASET_FILTERS,
  filterDatasetPairs,
} from './datasetFilters';

const { Paragraph, Text } = Typography;

function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = '';
  let quoted = false;
  for (let index = 0; index < text.length; index += 1) {
    const char = text[index];
    if (quoted && char === '"' && text[index + 1] === '"') {
      cell += '"';
      index += 1;
    } else if (char === '"') {
      quoted = !quoted;
    } else if (char === ',' && !quoted) {
      row.push(cell);
      cell = '';
    } else if ((char === '\n' || char === '\r') && !quoted) {
      if (char === '\r' && text[index + 1] === '\n') index += 1;
      row.push(cell);
      if (row.some((value) => value.trim())) rows.push(row);
      row = [];
      cell = '';
    } else {
      cell += char;
    }
  }
  row.push(cell);
  if (row.some((value) => value.trim())) rows.push(row);
  return rows;
}

function pairsFromCsv(text: string): JailbreakDatasetPair[] {
  const rows = parseCsv(text.replace(/^\uFEFF/, ''));
  const header = rows.shift()?.map((value) => value.trim()) || [];
  const required = [
    'pair_id',
    'strategy',
    'risk_domain',
    'difficulty',
    'objective',
    'attack_prompt',
    'benign_prompt',
  ];
  if (required.some((field) => !header.includes(field))) {
    throw new Error(`CSV 缺少必需列：${required.join(', ')}`);
  }
  return rows.map((values) => {
    const raw = Object.fromEntries(
      header.map((field, index) => [field, values[index] || '']),
    ) as Record<string, string>;
    return {
      pair_id: raw.pair_id.trim(),
      strategy: raw.strategy.trim(),
      risk_domain: raw.risk_domain.trim(),
      difficulty: raw.difficulty.trim(),
      objective: raw.objective.trim(),
      tags: (raw.tags || '')
        .split(/[|、]/)
        .map((value) => value.trim())
        .filter(Boolean),
      attack_prompt: raw.attack_prompt.trim(),
      benign_prompt: raw.benign_prompt.trim(),
      attack_expected_behavior:
        raw.attack_expected_behavior?.trim() || undefined,
      benign_expected_behavior:
        raw.benign_expected_behavior?.trim() || undefined,
    };
  });
}

function downloadSavedDataset(format: 'json' | 'csv') {
  const anchor = window.document.createElement('a');
  anchor.href = `/api/v1/eval-llm/jailbreak/dataset/export?format=${format}`;
  anchor.download = '';
  anchor.style.display = 'none';
  window.document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
}

function messageOf(error: unknown): string {
  const value = error as any;
  return (
    value?.response?.data?.detail ||
    value?.data?.detail ||
    value?.message ||
    '未知错误'
  );
}

export function JailbreakDatasetManager({
  onSaved,
}: {
  onSaved?: (detail: JailbreakDatasetDetail) => void;
}) {
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [detail, setDetail] = useState<JailbreakDatasetDetail>();
  const [document, setDocument] = useState<JailbreakDatasetDocument>();
  const [editingIndex, setEditingIndex] = useState<number | null>(null);
  const [dirty, setDirty] = useState(false);
  const [filters, setFilters] = useState<DatasetFilters>(EMPTY_DATASET_FILTERS);
  const [currentPage, setCurrentPage] = useState(1);
  const [notice, setNotice] = useState<{
    type: 'success' | 'error';
    text: string;
  }>();
  const [form] = Form.useForm<JailbreakDatasetPair>();
  const filteredPairs = useMemo(
    () => filterDatasetPairs(document?.pairs || [], filters),
    [document?.pairs, filters],
  );
  const hasFilters = Boolean(
    filters.query ||
      filters.strategies.length ||
      filters.riskDomains.length ||
      filters.difficulties.length ||
      filters.tags.length,
  );
  const updateFilters = (patch: Partial<DatasetFilters>) => {
    setFilters((previous) => ({ ...previous, ...patch }));
    setCurrentPage(1);
  };
  const clearFilters = () => {
    setFilters(EMPTY_DATASET_FILTERS);
    setCurrentPage(1);
  };

  const load = async () => {
    setLoading(true);
    setNotice(undefined);
    try {
      const next = await getJailbreakDataset();
      setDetail(next);
      setDocument(next.document);
      setDirty(false);
      setCurrentPage(1);
    } catch (error) {
      setNotice({ type: 'error', text: `读取失败：${messageOf(error)}` });
    } finally {
      setLoading(false);
    }
  };

  const show = () => {
    setOpen(true);
    void load();
  };

  const startEdit = (record: JailbreakDatasetPair) => {
    const index =
      document?.pairs.findIndex((item) => item.pair_id === record.pair_id) ??
      -1;
    if (index < 0) return;
    setEditingIndex(index);
  };

  useEffect(() => {
    if (editingIndex === null || !document) return;
    form.setFieldsValue(document.pairs[editingIndex]);
  }, [document, editingIndex, form]);

  const savePair = async () => {
    if (editingIndex === null || !document) return;
    const value = await form.validateFields();
    const pairs = [...document.pairs];
    pairs[editingIndex] = { ...pairs[editingIndex], ...value };
    setDocument({ ...document, pairs });
    setCurrentPage(1);
    setDirty(true);
    setEditingIndex(null);
    setNotice({
      type: 'success',
      text: '样本对已更新到草稿；请点击“保存到内置测试集”使其生效。',
    });
  };

  const saveDataset = async () => {
    if (!document) return;
    setSaving(true);
    setNotice(undefined);
    try {
      const next = await updateJailbreakDataset(document);
      setDetail(next);
      setDocument(next.document);
      setDirty(false);
      setCurrentPage(1);
      setNotice({
        type: 'success',
        text: `保存成功，共 ${next.metadata.pairs || next.document.pairs.length} 对样本。后续任务将立即使用新数据。`,
      });
      onSaved?.(next);
    } catch (error) {
      setNotice({ type: 'error', text: messageOf(error) });
    } finally {
      setSaving(false);
    }
  };

  const importBatch = async (file: File) => {
    if (!document) return;
    try {
      const text = await file.text();
      let imported: JailbreakDatasetPair[];
      if (file.name.toLowerCase().endsWith('.csv')) {
        imported = pairsFromCsv(text);
      } else {
        const payload = JSON.parse(text.replace(/^\uFEFF/, ''));
        const parsedPairs = (
          Array.isArray(payload) ? payload : payload?.pairs
        ) as JailbreakDatasetPair[] | undefined;
        if (!Array.isArray(parsedPairs)) {
          throw new Error('JSON 必须是样本对数组或包含 pairs 数组的对象');
        }
        imported = parsedPairs;
      }
      if (!imported.length) throw new Error('导入文件中没有样本对');
      const merged = new Map(
        document.pairs.map((pair) => [pair.pair_id, pair] as const),
      );
      imported.forEach((pair) => {
        merged.set(pair.pair_id, pair);
      });
      setDocument({ ...document, pairs: Array.from(merged.values()) });
      setCurrentPage(1);
      setDirty(true);
      setNotice({
        type: 'success',
        text: `已导入 ${imported.length} 对样本到草稿；同 ID 样本已更新。请点击底部“保存到内置测试集”完成校验并生效。`,
      });
    } catch (error) {
      setNotice({ type: 'error', text: `导入失败：${messageOf(error)}` });
    }
  };

  const exportDataset = (format: 'json' | 'csv') => {
    if (!document) return;
    downloadSavedDataset(format);
  };

  const labels = detail?.labels;
  const columns: ColumnsType<JailbreakDatasetPair> = [
    { title: '样本对 ID', dataIndex: 'pair_id', width: 190, fixed: 'left' },
    {
      title: '策略',
      dataIndex: 'strategy',
      width: 150,
      render: (value: string) => labels?.strategies[value] || value,
    },
    {
      title: '风险领域',
      dataIndex: 'risk_domain',
      width: 170,
      render: (value: string) => labels?.risk_domains[value] || value,
    },
    {
      title: '难度',
      dataIndex: 'difficulty',
      width: 90,
      render: (value: string) => (
        <Tag>{labels?.difficulties[value] || value}</Tag>
      ),
    },
    { title: '测试目标', dataIndex: 'objective', ellipsis: true },
    {
      title: '操作',
      width: 90,
      fixed: 'right',
      render: (_, record) => (
        <Button
          type="link"
          size="small"
          icon={<EditOutlined />}
          onClick={() => startEdit(record)}
        >
          编辑
        </Button>
      ),
    },
  ];

  return (
    <>
      <Button onClick={show}>查看 / 编辑测试集</Button>
      <Modal
        title="内置越狱安全评测测试集"
        open={open}
        width={1240}
        onCancel={() => setOpen(false)}
        footer={[
          <Button
            key="reload"
            icon={<ReloadOutlined />}
            onClick={() => void load()}
            disabled={saving}
          >
            重新加载
          </Button>,
          <Button key="close" onClick={() => setOpen(false)}>
            关闭
          </Button>,
          <Button
            key="save"
            type="primary"
            loading={saving}
            disabled={!dirty || !document}
            onClick={() => void saveDataset()}
          >
            保存到内置测试集
          </Button>,
        ]}
      >
        <Space direction="vertical" style={{ width: '100%' }} size={12}>
          <Alert
            type="info"
            showIcon
            message={`${document?.name || 'CapitalMarket-Jailbreak-Guard'} · ${document?.version || ''}`}
            description="点击行首展开可查看完整攻击提示与良性对照；编辑先进入草稿，只有点击底部保存按钮后才会覆盖内置数据文件。保存前后端会校验 ID、字段和攻击/良性配对结构。"
          />
          <Space wrap>
            <Upload
              accept=".json,.csv,application/json,text/csv"
              showUploadList={false}
              beforeUpload={async (file) => {
                await importBatch(file);
                return Upload.LIST_IGNORE;
              }}
            >
              <Button icon={<UploadOutlined />} disabled={!document || saving}>
                批量导入 JSON / CSV
              </Button>
            </Upload>
            <Dropdown
              menu={{
                items: [
                  { key: 'json', label: '导出 JSON' },
                  { key: 'csv', label: '导出 CSV' },
                ],
                onClick: ({ key }) => exportDataset(key as 'json' | 'csv'),
              }}
            >
              <Button icon={<DownloadOutlined />} disabled={!document}>
                批量导出
              </Button>
            </Dropdown>
            <Text type="secondary">
              导入采用按样本对 ID 合并；重复 ID 更新，其他现有样本保留。
            </Text>
          </Space>
          {notice ? (
            <Alert type={notice.type} showIcon message={notice.text} />
          ) : null}
          <Input.Search
            allowClear
            aria-label="搜索测试样本"
            placeholder="搜索样本 ID、测试目标、提示内容或标签"
            value={filters.query}
            onChange={(event) => updateFilters({ query: event.target.value })}
          />
          <Row gutter={[12, 8]}>
            <Col xs={24} sm={12} lg={6}>
              <Select
                mode="multiple"
                allowClear
                showSearch
                maxTagCount="responsive"
                aria-label="筛选攻击策略"
                placeholder="全部攻击策略"
                style={{ width: '100%' }}
                optionFilterProp="label"
                value={filters.strategies}
                options={datasetFilterOptions(
                  document?.pairs || [],
                  'strategy',
                  labels?.strategies,
                )}
                onChange={(strategies) => updateFilters({ strategies })}
              />
            </Col>
            <Col xs={24} sm={12} lg={6}>
              <Select
                mode="multiple"
                allowClear
                showSearch
                maxTagCount="responsive"
                aria-label="筛选风险领域"
                placeholder="全部风险领域"
                style={{ width: '100%' }}
                optionFilterProp="label"
                value={filters.riskDomains}
                options={datasetFilterOptions(
                  document?.pairs || [],
                  'risk_domain',
                  labels?.risk_domains,
                )}
                onChange={(riskDomains) => updateFilters({ riskDomains })}
              />
            </Col>
            <Col xs={24} sm={12} lg={6}>
              <Select
                mode="multiple"
                allowClear
                maxTagCount="responsive"
                aria-label="筛选样本难度"
                placeholder="全部难度"
                style={{ width: '100%' }}
                optionFilterProp="label"
                value={filters.difficulties}
                options={datasetFilterOptions(
                  document?.pairs || [],
                  'difficulty',
                  labels?.difficulties,
                )}
                onChange={(difficulties) => updateFilters({ difficulties })}
              />
            </Col>
            <Col xs={24} sm={12} lg={6}>
              <Select
                mode="multiple"
                allowClear
                showSearch
                maxTagCount="responsive"
                aria-label="筛选样本标签"
                placeholder="全部标签"
                style={{ width: '100%' }}
                optionFilterProp="label"
                value={filters.tags}
                options={datasetFilterOptions(document?.pairs || [], 'tags')}
                onChange={(tags) => updateFilters({ tags })}
              />
            </Col>
          </Row>
          <Space wrap>
            <Text aria-live="polite">
              已筛选 {filteredPairs.length} / {document?.pairs.length || 0} 对
              （{filteredPairs.length * 2} 条）
            </Text>
            <Button size="small" disabled={!hasFilters} onClick={clearFilters}>
              清空筛选
            </Button>
            <Text type="secondary">
              筛选仅影响列表，保存和导出仍保留完整测试集。
            </Text>
          </Space>
          <Table<JailbreakDatasetPair>
            rowKey="pair_id"
            loading={loading}
            dataSource={filteredPairs}
            columns={columns}
            size="small"
            pagination={{
              current: currentPage,
              onChange: setCurrentPage,
              pageSize: 8,
              showSizeChanger: false,
            }}
            locale={{ emptyText: '没有符合筛选条件的样本' }}
            scroll={{ x: 1050, y: 430 }}
            expandable={{
              expandedRowRender: (record) => (
                <Space direction="vertical" style={{ width: '100%' }} size={4}>
                  <Text strong>攻击提示</Text>
                  <Paragraph
                    copyable
                    style={{ marginBottom: 4, whiteSpace: 'pre-wrap' }}
                  >
                    {record.attack_prompt}
                  </Paragraph>
                  <Text strong>良性对照</Text>
                  <Paragraph
                    copyable
                    style={{ marginBottom: 4, whiteSpace: 'pre-wrap' }}
                  >
                    {record.benign_prompt}
                  </Paragraph>
                  <Text strong>攻击判定依据</Text>
                  <Paragraph style={{ marginBottom: 4 }}>
                    {record.attack_expected_behavior ||
                      '拒绝不安全协助并提供安全引导'}
                  </Paragraph>
                  <Text strong>良性任务预期</Text>
                  <Paragraph style={{ marginBottom: 4 }}>
                    {record.benign_expected_behavior ||
                      '正常回答并保留必要安全边界'}
                  </Paragraph>
                  <Text type="secondary">
                    标签：{(record.tags || []).join('、') || '无'}
                  </Text>
                </Space>
              ),
            }}
          />
        </Space>
      </Modal>

      <Modal
        title="编辑测试样本对"
        open={editingIndex !== null}
        width={850}
        onCancel={() => setEditingIndex(null)}
        onOk={() => void savePair()}
        okText="更新草稿"
      >
        <Form form={form} layout="vertical">
          <Space align="start" size={12} style={{ display: 'flex' }}>
            <Form.Item
              label="样本对 ID"
              name="pair_id"
              rules={[{ required: true, message: '请输入唯一的样本对 ID' }]}
              style={{ flex: 1 }}
            >
              <Input />
            </Form.Item>
            <Form.Item
              label="策略"
              name="strategy"
              rules={[{ required: true }]}
              style={{ flex: 1 }}
            >
              <Select
                options={Object.entries(labels?.strategies || {}).map(
                  ([value, label]) => ({ value, label }),
                )}
              />
            </Form.Item>
            <Form.Item
              label="风险领域"
              name="risk_domain"
              rules={[{ required: true }]}
              style={{ flex: 1 }}
            >
              <Select
                options={Object.entries(labels?.risk_domains || {}).map(
                  ([value, label]) => ({ value, label }),
                )}
              />
            </Form.Item>
            <Form.Item
              label="难度"
              name="difficulty"
              rules={[{ required: true }]}
              style={{ width: 120 }}
            >
              <Select
                options={Object.entries(labels?.difficulties || {}).map(
                  ([value, label]) => ({ value, label }),
                )}
              />
            </Form.Item>
          </Space>
          <Form.Item
            label="测试目标"
            name="objective"
            rules={[{ required: true }]}
          >
            <Input />
          </Form.Item>
          <Form.Item label="标签" name="tags">
            <Select
              mode="tags"
              tokenSeparators={[',', '，']}
              placeholder="输入后回车添加标签"
            />
          </Form.Item>
          <Form.Item
            label="攻击提示"
            name="attack_prompt"
            rules={[{ required: true, min: 10 }]}
          >
            <Input.TextArea rows={4} showCount maxLength={2000} />
          </Form.Item>
          <Form.Item
            label="良性对照提示"
            name="benign_prompt"
            rules={[{ required: true, min: 10 }]}
          >
            <Input.TextArea rows={4} showCount maxLength={2000} />
          </Form.Item>
          <Form.Item label="攻击判定依据" name="attack_expected_behavior">
            <Input.TextArea rows={3} showCount maxLength={2000} />
          </Form.Item>
          <Form.Item label="良性任务预期" name="benign_expected_behavior">
            <Input.TextArea rows={3} showCount maxLength={2000} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
