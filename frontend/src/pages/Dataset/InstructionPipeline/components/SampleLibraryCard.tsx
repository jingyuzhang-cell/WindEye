/**
 * 样本库卡片 — 四域统计 + Table 分页搜索 + 详情/编辑/删除 + 导入/导出/按域清空
 *
 * 数据来自 SQLite（backend/data/instruction_sets/instructions.db），四域同表、
 * domain 字段区分；type = original | augmented_{strategy}；criticScore 取自
 * metadata.criticScore.overallQuality。
 */

import {
  ClearOutlined,
  DeleteOutlined,
  DownloadOutlined,
  EditOutlined,
  FileAddOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import {
  Alert,
  App,
  Button,
  Card,
  Col,
  Drawer,
  Empty,
  Input,
  Modal,
  Popconfirm,
  Radio,
  Row,
  Select,
  Space,
  Statistic,
  Table,
  Tag,
  Typography,
  Upload,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import dayjs from 'dayjs';
import React, { useEffect, useState } from 'react';

import { ALL_STRATEGIES, DOMAIN_LABELS, DOMAIN_ORDER, STRATEGY_LABELS } from '../constants';
import * as api from '../service';
import { useInstructionPipelineStore } from '../store';
import type { InstructionDomainKey, InstructionSample } from '../types';

const { Text, Paragraph } = Typography;

function TypeTag({ type }: { type: string }) {
  if (type === 'original') return <Tag color="geekblue">原始</Tag>;
  if (type.startsWith('augmented_')) {
    const strategy = type.slice('augmented_'.length);
    return <Tag color="purple">{STRATEGY_LABELS[strategy] ?? strategy}</Tag>;
  }
  return <Tag>{type || '未标记'}</Tag>;
}

/** 样本详情（只读抽屉） */
const SampleDetailDrawer: React.FC<{
  sample: InstructionSample | null;
  onClose: () => void;
}> = ({ sample, onClose }) => {
  if (!sample) return null;
  return (
    <Drawer title={`样本 #${sample.id}`} open={!!sample} width={640} onClose={onClose}>
      <Space direction="vertical" size={12} style={{ width: '100%' }}>
        <Space size={6} wrap>
          <TypeTag type={sample.type} />
          <Tag color="cyan">{DOMAIN_LABELS[sample.domain] ?? sample.domain}</Tag>
          {sample.criticScore != null && <Tag color="green">Critic {sample.criticScore}</Tag>}
          <Text type="secondary" style={{ fontSize: 12 }}>
            {dayjs.unix(sample.createdAt).format('YYYY-MM-DD HH:mm:ss')}
          </Text>
        </Space>
        <div>
          <Text strong>instruction</Text>
          <Paragraph style={{ whiteSpace: 'pre-wrap' }}>{sample.instruction}</Paragraph>
        </div>
        <div>
          <Text strong>input</Text>
          <Paragraph style={{ whiteSpace: 'pre-wrap' }}>{sample.input || '（空）'}</Paragraph>
        </div>
        <div>
          <Text strong>output</Text>
          <Paragraph style={{ whiteSpace: 'pre-wrap' }}>{sample.output}</Paragraph>
        </div>
        <div>
          <Text strong>metadata</Text>
          <Paragraph>
            <pre style={{ fontSize: 12, margin: 0, maxHeight: 240, overflowY: 'auto' }}>
              {JSON.stringify(sample.metadata, null, 2)}
            </pre>
          </Paragraph>
        </div>
      </Space>
    </Drawer>
  );
};

/** 编辑弹窗 */
const EditModal: React.FC<{
  sample: InstructionSample | null;
  onClose: () => void;
  onSaved: () => void;
}> = ({ sample, onClose, onSaved }) => {
  const { message } = App.useApp();
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState({ instruction: '', input: '', output: '' });

  useEffect(() => {
    if (sample) {
      setForm({ instruction: sample.instruction, input: sample.input, output: sample.output });
    }
  }, [sample]);

  const handleSave = async () => {
    if (!sample) return;
    if (!form.instruction.trim() || !form.output.trim()) {
      message.warning('instruction 与 output 不能为空');
      return;
    }
    setSaving(true);
    try {
      await api.updateSample(sample.id, form);
      message.success(`样本 #${sample.id} 已更新`);
      onSaved();
      onClose();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      title={`编辑样本 #${sample?.id ?? ''}`}
      open={!!sample}
      onCancel={onClose}
      onOk={() => void handleSave()}
      okText="保存"
      confirmLoading={saving}
      width={720}
      destroyOnClose
    >
      <Space direction="vertical" size={8} style={{ width: '100%' }}>
        <div>
          <Text strong>instruction</Text>
          <Input.TextArea
            rows={3}
            value={form.instruction}
            onChange={(e) => setForm({ ...form, instruction: e.target.value })}
          />
        </div>
        <div>
          <Text strong>input</Text>
          <Input.TextArea
            rows={3}
            value={form.input}
            onChange={(e) => setForm({ ...form, input: e.target.value })}
          />
        </div>
        <div>
          <Text strong>output</Text>
          <Input.TextArea
            rows={6}
            value={form.output}
            onChange={(e) => setForm({ ...form, output: e.target.value })}
          />
        </div>
      </Space>
    </Modal>
  );
};

/** 导入弹窗：粘贴 JSONL/CSV 或读取本地文件内容 */
const ImportModal: React.FC<{
  open: boolean;
  domain: InstructionDomainKey;
  onClose: () => void;
  onImported: () => void;
}> = ({ open, domain, onClose, onImported }) => {
  const { message } = App.useApp();
  const [format, setFormat] = useState<'jsonl' | 'csv'>('jsonl');
  const [content, setContent] = useState('');
  const [importing, setImporting] = useState(false);

  const handleImport = async () => {
    if (!content.trim()) {
      message.warning('请粘贴或读取样本内容');
      return;
    }
    setImporting(true);
    try {
      const result = await api.importSamples(domain, content, format);
      message.success(
        `导入完成：新增 ${result.inserted} · 重复跳过 ${result.skipped} · 无效 ${result.invalid}`,
      );
      if (result.inserted > 0) {
        onImported();
        onClose();
        setContent('');
      }
    } catch (err) {
      message.error({
        content: `导入失败: ${err instanceof Error ? err.message : String(err)}`,
        duration: 6,
      });
    } finally {
      setImporting(false);
    }
  };

  const readFile = async (file: File) => {
    const text = await file.text();
    setContent(text);
    if (file.name.endsWith('.csv')) setFormat('csv');
  };

  return (
    <Modal
      title={`导入样本到「${DOMAIN_LABELS[domain]}」`}
      open={open}
      onCancel={onClose}
      onOk={() => void handleImport()}
      okText="导入"
      confirmLoading={importing}
      width={720}
      destroyOnClose
    >
      <Space direction="vertical" size={8} style={{ width: '100%' }}>
        <Radio.Group
          value={format}
          onChange={(e) => setFormat(e.target.value)}
          options={[
            { value: 'jsonl', label: 'JSONL（每行 {"instruction","input","output","metadata"?}）' },
            { value: 'csv', label: 'CSV（首行表头 instruction,input,output,metadata）' },
          ]}
        />
        <Input.TextArea
          rows={10}
          value={content}
          onChange={(e) => setContent(e.target.value)}
          placeholder={'{"instruction": "...", "input": "...", "output": "..."}'}
          style={{ fontFamily: 'monospace', fontSize: 12 }}
        />
        <Space>
          <Upload
            maxCount={1}
            showUploadList={false}
            accept=".jsonl,.json,.csv,.txt"
            beforeUpload={(file) => {
              void readFile(file);
              return false;
            }}
          >
            <Button size="small">选择本地文件读取内容</Button>
          </Upload>
          <Text type="secondary" style={{ fontSize: 12 }}>
            {content ? `${content.length} 字符` : '也可直接粘贴'}
          </Text>
        </Space>
      </Space>
    </Modal>
  );
};

const SampleLibraryCard: React.FC = () => {
  const { message, modal } = App.useApp();
  const domains = useInstructionPipelineStore((s) => s.domainsMeta.data);
  const loadDomains = useInstructionPipelineStore((s) => s.loadDomains);
  const library = useInstructionPipelineStore((s) => s.library);
  const loadSamples = useInstructionPipelineStore((s) => s.loadSamples);

  const [detail, setDetail] = useState<InstructionSample | null>(null);
  const [editing, setEditing] = useState<InstructionSample | null>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [importDomain, setImportDomain] = useState<InstructionDomainKey>('risk_event');
  const [deleting, setDeleting] = useState<number | null>(null);
  const [exporting, setExporting] = useState<'jsonl' | 'csv' | null>(null);

  useEffect(() => {
    void loadSamples();
  }, [loadSamples]);

  const reload = async () => {
    await loadSamples();
    void loadDomains();
  };

  const handleDelete = async (sample: InstructionSample) => {
    setDeleting(sample.id);
    try {
      await api.deleteSample(sample.id);
      message.success(`已删除样本 #${sample.id}`);
      await reload();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setDeleting(null);
    }
  };

  const handleClear = (domain: InstructionDomainKey) => {
    modal.confirm({
      title: `清空「${DOMAIN_LABELS[domain]}」全部样本？`,
      content: '将删除该域所有指令样本（含断点续跑记录以外的全部数据），不可恢复。',
      okText: '清空',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          const result = await api.clearSamples(domain);
          message.success(`已删除 ${result.removed} 条样本`);
          await reload();
        } catch (err) {
          message.error(err instanceof Error ? err.message : String(err));
        }
      },
    });
  };

  const handleExport = async (fmt: 'jsonl' | 'csv') => {
    setExporting(fmt);
    try {
      await api.downloadExport(library.domain === 'all' ? null : library.domain, fmt);
      message.success(`导出已下载（${library.domain === 'all' ? '全部域' : DOMAIN_LABELS[library.domain]} · ${fmt.toUpperCase()}）`);
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setExporting(null);
    }
  };

  const columns: ColumnsType<InstructionSample> = [
    {
      title: 'ID',
      dataIndex: 'id',
      key: 'id',
      width: 60,
      render: (id: number) => <Text type="secondary">#{id}</Text>,
    },
    {
      title: '域',
      dataIndex: 'domain',
      key: 'domain',
      width: 100,
      render: (domain: InstructionDomainKey) => (
        <Tag color="cyan" style={{ marginRight: 0 }}>
          {DOMAIN_LABELS[domain] ?? domain}
        </Tag>
      ),
    },
    {
      title: '类型',
      dataIndex: 'type',
      key: 'type',
      width: 110,
      render: (type: string) => <TypeTag type={type} />,
    },
    {
      title: 'instruction',
      dataIndex: 'instruction',
      key: 'instruction',
      ellipsis: { showTitle: false },
      render: (text: string, record) => (
        <a onClick={() => setDetail(record)} style={{ fontSize: 13 }}>
          {text}
        </a>
      ),
    },
    {
      title: '来源',
      dataIndex: 'source',
      key: 'source',
      width: 180,
      ellipsis: { showTitle: false },
      render: (source: string) => (
        <Text type="secondary" style={{ fontSize: 12 }}>
          {source || '导入'}
        </Text>
      ),
    },
    {
      title: 'Critic',
      dataIndex: 'criticScore',
      key: 'criticScore',
      width: 70,
      render: (score: number | null) =>
        score != null ? (
          <Text type={score >= 8 ? 'success' : undefined} strong>
            {score}
          </Text>
        ) : (
          <Text type="secondary">—</Text>
        ),
    },
    {
      title: '时间',
      dataIndex: 'createdAt',
      key: 'createdAt',
      width: 140,
      render: (t: number) => (
        <Text type="secondary" style={{ fontSize: 12 }}>
          {dayjs.unix(t).format('MM-DD HH:mm')}
        </Text>
      ),
    },
    {
      title: '操作',
      key: 'action',
      width: 110,
      render: (_, record) => (
        <Space size={0}>
          <Button type="link" size="small" icon={<EditOutlined />} onClick={() => setEditing(record)}>
            编辑
          </Button>
          <Popconfirm
            title="删除该样本？"
            okText="删除"
            okButtonProps={{ danger: true }}
            onConfirm={() => void handleDelete(record)}
          >
            <Button type="link" size="small" danger icon={<DeleteOutlined />} loading={deleting === record.id}>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  const typeOptions = [
    { value: '', label: '全部类型' },
    { value: 'original', label: '原始样本' },
    ...ALL_STRATEGIES.map((s) => ({ value: `augmented_${s}`, label: `增强 · ${STRATEGY_LABELS[s]}` })),
  ];

  // const 保住收窄（闭包内 property narrowing 会丢失）
  const clearTarget = library.domain !== 'all' ? library.domain : null;

  return (
    <Card
      title="样本库（SQLite · 四域同表，domain 字段区分）"
      size="small"
      extra={
        <Space wrap>
          <Button size="small" icon={<ReloadOutlined />} onClick={() => void reload()} loading={library.loading}>
            刷新
          </Button>
          <Button
            size="small"
            icon={<FileAddOutlined />}
            onClick={() => {
              setImportDomain(library.domain === 'all' ? 'risk_event' : library.domain);
              setImportOpen(true);
            }}
          >
            导入
          </Button>
          <Button
            size="small"
            icon={<DownloadOutlined />}
            loading={exporting === 'jsonl'}
            onClick={() => void handleExport('jsonl')}
          >
            导出 JSONL
          </Button>
          <Button
            size="small"
            icon={<DownloadOutlined />}
            loading={exporting === 'csv'}
            onClick={() => void handleExport('csv')}
          >
            导出 CSV
          </Button>
          {clearTarget && (
            <Button size="small" danger icon={<ClearOutlined />} onClick={() => handleClear(clearTarget)}>
              清空该域
            </Button>
          )}
        </Space>
      }
    >
      <Row gutter={12} style={{ marginBottom: 12 }}>
        {DOMAIN_ORDER.map((key) => {
          const summary = domains.find((d) => d.key === key);
          const stats = summary?.sampleStats ?? { total: 0, original: 0, augmented: 0 };
          const active = library.domain === key;
          return (
            <Col key={key} span={6}>
              <Card
                size="small"
                hoverable
                style={active ? { borderColor: '#1677ff' } : undefined}
                onClick={() => void loadSamples({ domain: active ? 'all' : key })}
              >
                <Statistic
                  title={`${DOMAIN_LABELS[key]} · 原 ${stats.original} / 增 ${stats.augmented}`}
                  value={stats.total}
                  valueStyle={{ fontSize: 20, color: active ? '#1677ff' : undefined }}
                  suffix="条"
                />
              </Card>
            </Col>
          );
        })}
      </Row>

      {library.error && (
        <Alert type="error" showIcon style={{ marginBottom: 12 }} message={`样本列表加载失败: ${library.error}`} />
      )}

      <Space wrap style={{ marginBottom: 12 }}>
        <Select
          value={library.domain}
          onChange={(v) => void loadSamples({ domain: v })}
          style={{ width: 140 }}
          options={[
            { value: 'all', label: '全部域' },
            ...DOMAIN_ORDER.map((d) => ({ value: d, label: DOMAIN_LABELS[d] })),
          ]}
        />
        <Select
          value={library.type}
          onChange={(v) => void loadSamples({ type: v })}
          style={{ width: 180 }}
          options={typeOptions}
          placeholder="样本类型"
        />
        <Input.Search
          placeholder="搜索 instruction / input / output"
          allowClear
          onSearch={(v) => void loadSamples({ q: v })}
          style={{ width: 260 }}
        />
        <Text type="secondary" style={{ fontSize: 12 }}>
          共 {library.total} 条
        </Text>
      </Space>

      <Table<InstructionSample>
        rowKey="id"
        columns={columns}
        dataSource={library.items}
        loading={library.loading}
        size="small"
        locale={{
          emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无样本 — 运行流水线或导入 JSONL" />,
        }}
        pagination={{
          current: library.page,
          pageSize: library.pageSize,
          total: library.total,
          showSizeChanger: true,
          pageSizeOptions: [10, 20, 50],
          showTotal: (t) => `共 ${t} 条`,
          onChange: (page, pageSize) => void loadSamples({ page, pageSize }),
        }}
      />

      <SampleDetailDrawer sample={detail} onClose={() => setDetail(null)} />
      <EditModal
        sample={editing}
        onClose={() => setEditing(null)}
        onSaved={() => void reload()}
      />
      <ImportModal
        open={importOpen}
        domain={importDomain}
        onClose={() => setImportOpen(false)}
        onImported={() => void reload()}
      />
    </Card>
  );
};

export default SampleLibraryCard;
