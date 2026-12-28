import { DownloadOutlined, PlusOutlined, RocketOutlined, UploadOutlined } from '@ant-design/icons';
import { ProCard } from '@ant-design/pro-components';
import {
  Alert,
  App,
  Button,
  Col,
  Drawer,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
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
import React, { useEffect, useRef, useState } from 'react';
import ResizableTable from '@/components/ResizableTable';
import {
  governanceListApi,
  samplingApi,
  type BlacklistImportResponse,
  type BlacklistItem,
  type MixedSamplingResponse,
  type SamplingBatchItem,
} from '@/api/governanceList';
import BlacklistDetailDrawer from './BlacklistDetailDrawer';
import SamplingConfirmModal, { type ConfirmSampleRow } from './SamplingConfirmModal';

const LEVEL_CARDS = [
  { level: 'Ⅰ级', label: '低风险', color: '#52c41a' },
  { level: 'Ⅱ级', label: '一般风险', color: '#1677ff' },
  { level: 'Ⅲ级', label: '中等风险', color: '#faad14' },
  { level: 'Ⅳ级', label: '较高风险', color: '#fa8c16' },
  { level: 'Ⅴ级', label: '高风险', color: '#f5222d' },
];

const LEVEL_TAGS: Record<number, { color: string; label: string }> = {
  1: { color: 'green', label: 'Ⅰ级' },
  2: { color: 'blue', label: 'Ⅱ级' },
  3: { color: 'gold', label: 'Ⅲ级' },
  4: { color: 'orange', label: 'Ⅳ级' },
  5: { color: 'red', label: 'Ⅴ级' },
};

const SOURCE_LABELS: Record<string, string> = {
  auto_analysis: '自动分析',
  manual: '人工',
  import: '导入',
};

/** 黑名单来源 Tag */
const SOURCE_META: Record<string, { color: string; label: string }> = {
  manual: { color: 'gold', label: '人工' },
  auto_analysis: { color: 'blue', label: '协同监管分析' },
  import: { color: 'cyan', label: 'Excel导入' },
};

/**
 * 黑名单管理（分级监管，五级）
 * 真实名单 CRUD：筛选 / 新增 / 编辑 / 移出 / 导出（数据落 MySQL）。
 * 页面内嵌分级比例随机抽样：抽取结果写入当前样本库黑名单分区。
 */
const BlackList: React.FC = () => {
  const { message } = App.useApp();
  const [loading, setLoading] = useState(false);
  const [rows, setRows] = useState<BlacklistItem[]>([]);
  const [total, setTotal] = useState(0);
  // 风险等级分布（后端全量统计，不受分页影响）
  const [levelStats, setLevelStats] = useState<Record<number, number>>({ 1: 0, 2: 0, 3: 0, 4: 0, 5: 0 });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [keyword, setKeyword] = useState('');
  const [riskLevel, setRiskLevel] = useState<number | undefined>();
  const [source, setSource] = useState<string | undefined>();
  const [status, setStatus] = useState<number | undefined>();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editing, setEditing] = useState<BlacklistItem | null>(null);
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm();
  const [importOpen, setImportOpen] = useState(false);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importing, setImporting] = useState(false);
  const [importResult, setImportResult] = useState<BlacklistImportResponse | null>(null);
  // 黑名单分级比例抽样
  const [sampling, setSampling] = useState(false);
  const [sampleForm] = Form.useForm();
  const [lastBatch, setLastBatch] = useState<SamplingBatchItem | null>(null);
  const [lastSample, setLastSample] = useState<{
    batch_no: string;
    count: number;
    quotas: Record<number, number>;
    pickedByLevel: Record<number, number>;
  } | null>(null);
  // 抽样两段式：预览（dry-run）→ 确认弹窗剔除 → 确认导入
  const [confirmLoading, setConfirmLoading] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [preview, setPreview] = useState<MixedSamplingResponse | null>(null);
  const lastParamsRef = useRef<Record<string, any>>({});
  // 主体详情抽屉（与白名单一致：工商基础 / 上市信息 / 股东信息 + 分析属性）
  const [detailOpen, setDetailOpen] = useState(false);
  const [detailRow, setDetailRow] = useState<BlacklistItem | null>(null);

  /** 最近一次黑名单抽样批次（服务端筛选，只取最新一条） */
  useEffect(() => {
    samplingApi
      .batches({ sample_type: 'black', page: 1, pageSize: 1 })
      .then((resp) => setLastBatch(resp.data?.[0] ?? null))
      .catch(() => {});
  }, []);

  /** 执行分级比例抽样（防重复提交：loading + disabled） */
  const handleSample = async () => {
    const values = await sampleForm.validateFields().catch(() => null);
    if (!values) return;
    const ps: number[] = [values.p1, values.p2, values.p3, values.p4, values.p5];
    if (!ps.every((v) => v >= 0 && v <= 100)) {
      message.error('抽取比例必须在 0~100 之间');
      return;
    }
    if (!(ps[0] <= ps[1] && ps[1] <= ps[2] && ps[2] <= ps[3] && ps[3] <= ps[4])) {
      message.warning('提示：抽取比例未随风险等级递增，请确认配置是否符合预期');
    }
    const levelRatio: Record<string, number> = {};
    for (let i = 1; i <= 5; i++) levelRatio[String(i)] = Number(values[`p${i}`]) / 100;

    // 两段式：先 dry-run 预览候选，弹窗剔除后确认导入
    const params = {
      blacklist: { level_ratio: levelRatio, seed: values.seed ?? 42 },
      whitelist: { ratio: 0, min_coverage_ratio: 0 },
    };
    lastParamsRef.current = params;
    setSampling(true);
    try {
      const resp = await samplingApi.previewMixed(params);
      if (!resp.success) throw new Error(resp.error || '黑名单抽样预览失败');
      setPreview(resp);
      setModalOpen(true);
    } catch (err: any) {
      const detail = err?.data?.detail || err?.message || err;
      message.error(`抽样失败：${detail}`);
    } finally {
      setSampling(false);
    }
  };

  /** 确认导入：弹窗剔除后的最终样本覆盖刷新样本库（黑名单分区） */
  const handleConfirmImport = async (confirmedRows: ConfirmSampleRow[]) => {
    setConfirmLoading(true);
    try {
      const params = lastParamsRef.current || {};
      const resp = await samplingApi.confirmMixed({
        items: confirmedRows.map((r) => ({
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
        seed: params.blacklist?.seed ?? null,
      });
      if (!resp.success) throw new Error(resp.error || '导入样本库失败');
      const pickedByLevel: Record<number, number> = {};
      for (const r of resp.results ?? []) {
        if ((r.source_type ?? 'black') !== 'black') continue;
        const lv = Number(r.risk_level ?? 1);
        pickedByLevel[lv] = (pickedByLevel[lv] ?? 0) + 1;
      }
      setLastSample({
        batch_no: resp.batch_no ?? '',
        count: resp.black_count ?? 0,
        quotas: (preview?.quotas ?? {}) as Record<number, number>,
        pickedByLevel,
      });
      setLastBatch({
        id: 0,
        batch_no: resp.batch_no ?? '',
        sample_type: 'black',
        sample_method: 'level_ratio',
        sample_count: resp.black_count ?? 0,
        status: 'success',
        created_at: new Date().toLocaleString('zh-CN'),
      });
      message.success(`已导入样本库：黑名单 ${resp.black_count} 个（批次 ${resp.batch_no}）`);
      setModalOpen(false);
      setPreview(null);
    } catch (err: any) {
      const detail = err?.data?.detail || err?.message || err;
      message.error(`导入样本库失败：${detail}`);
    } finally {
      setConfirmLoading(false);
    }
  };

  /** 打开主体详情抽屉（工商基础 / 上市信息 / 股东信息 + 分析属性） */
  const openDetail = (row: BlacklistItem) => {
    setDetailRow(row);
    setDetailOpen(true);
  };

  const fetchList = async (p = page, ps = pageSize) => {
    setLoading(true);
    try {
      const params: Record<string, any> = { page: p, pageSize: ps };
      if (keyword) params.keyword = keyword;
      if (riskLevel) params.risk_level = riskLevel;
      if (source) params.source = source;
      if (status !== undefined) params.status = status;
      const resp = await governanceListApi.blacklist(params);
      setRows(resp.data || []);
      setTotal(resp.total || 0);
      // 等级分布以后端全量统计为准（缺省时回退为当前页统计）
      const stats: Record<number, number> = { 1: 0, 2: 0, 3: 0, 4: 0, 5: 0 };
      if (resp.level_stats) {
        for (const [k, v] of Object.entries(resp.level_stats)) {
          const lv = Number(k);
          if (stats[lv] !== undefined) stats[lv] = Number(v) || 0;
        }
      } else {
        for (const r of resp.data || []) {
          if (stats[r.risk_level] !== undefined) stats[r.risk_level] += 1;
        }
      }
      setLevelStats(stats);
    } catch (err: any) {
      message.error(`查询黑名单失败：${err?.message || err}`);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchList(1, pageSize);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSearch = () => {
    setPage(1);
    fetchList(1, pageSize);
  };

  const handleReset = () => {
    setKeyword('');
    setRiskLevel(undefined);
    setSource(undefined);
    setStatus(undefined);
    setPage(1);
    fetchList(1, pageSize);
  };

  const openCreate = () => {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({ subject_type: 'COMPANY', risk_level: 3, source: 'manual', status: 1 });
    setDrawerOpen(true);
  };

  const openEdit = (row: BlacklistItem) => {
    setEditing(row);
    form.setFieldsValue({
      subject_name: row.subject_name,
      subject_type: row.subject_type || 'COMPANY',
      risk_level: row.risk_level,
      risk_score: row.risk_score,
      reason: row.reason,
      source: row.source || 'manual',
      source_file: row.source_file || null,
      status: row.status ?? 1,
    });
    setDrawerOpen(true);
  };

  const handleSave = async () => {
    const values = await form.validateFields().catch(() => null);
    if (!values) return;
    setSaving(true);
    try {
      if (editing) {
        await governanceListApi.updateBlacklist(editing.id, values);
        message.success('黑名单已更新');
      } else {
        await governanceListApi.createBlacklist(values);
        message.success('已加入黑名单');
      }
      setDrawerOpen(false);
      fetchList(page, pageSize);
    } catch (err: any) {
      message.error(`保存失败：${err?.message || err}`);
    } finally {
      setSaving(false);
    }
  };

  const handleRemove = async (row: BlacklistItem) => {
    try {
      await governanceListApi.deleteBlacklist(row.id);
      message.success(`已移出黑名单：${row.subject_name}`);
      fetchList(page, pageSize);
    } catch (err: any) {
      message.error(`移出失败：${err?.message || err}`);
    }
  };

  /** 打开导入弹窗 */
  const openImport = () => {
    setImportFile(null);
    setImportResult(null);
    setImportOpen(true);
  };

  /** 执行 Excel 批量导入 */
  const handleImport = async () => {
    if (!importFile) {
      message.warning('请先选择要导入的 Excel 文件');
      return;
    }
    setImporting(true);
    try {
      const resp = await governanceListApi.importBlacklistExcel(importFile);
      setImportResult(resp);
      message.success(
        `导入完成：新增 ${resp.inserted} 条、更新 ${resp.updated} 条、失败 ${resp.failed} 条`,
      );
      fetchList(1, pageSize);
    } catch (err: any) {
      message.error(`导入失败：${err?.message || err}`);
    } finally {
      setImporting(false);
    }
  };

  const handleExport = () => {
    const params: Record<string, any> = {};
    if (keyword) params.keyword = keyword;
    if (riskLevel) params.risk_level = riskLevel;
    window.open(governanceListApi.blacklistExportUrl(params), '_blank');
  };

  const columns: ColumnsType<BlacklistItem> = [
    {
      title: '主体',
      dataIndex: 'subject_name',
      width: 200,
      ellipsis: true,
      render: (v: string, row) => (
        <Typography.Link onClick={() => openDetail(row)} title="查看工商 / 上市 / 股东信息与分析属性">
          {v}
        </Typography.Link>
      ),
    },
    {
      title: '等级',
      dataIndex: 'risk_level',
      width: 80,
      render: (v: number) => {
        const meta = LEVEL_TAGS[v] || { color: 'default', label: String(v) };
        return <Tag color={meta.color}>{meta.label}</Tag>;
      },
    },
    {
      title: '风险评分',
      dataIndex: 'risk_score',
      width: 100,
      render: (v: number | null) => (v === null || v === undefined ? '-' : String(v)),
    },
    {
      title: '纳入原因',
      dataIndex: 'reason',
      ellipsis: true,
      render: (v: string | null, row) =>
        row.evidence_summary ? (
          <Typography.Text ellipsis={{ tooltip: row.evidence_summary }} style={{ marginBottom: 0 }}>
            {v || '-'}
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {' '}
              · {row.evidence_summary}
            </Typography.Text>
          </Typography.Text>
        ) : (
          v || '-'
        ),
    },
    {
      title: '来源',
      dataIndex: 'source',
      width: 110,
      render: (v: string) => {
        const meta = SOURCE_META[v] || { color: 'default', label: v };
        return <Tag color={meta.color}>{meta.label}</Tag>;
      },
    },
    { title: '来源文件', dataIndex: 'source_file', width: 160, ellipsis: true, render: (v: string | null) => v || '-' },
    {
      title: '状态',
      dataIndex: 'status',
      width: 80,
      render: (v: number) => (v === 0 ? <Tag>已移出</Tag> : <Tag color="green">生效</Tag>),
    },
    {
      title: '操作',
      key: 'action',
      width: 185,
      render: (_, row) => (
        <Space size={4}>
          <Button size="small" type="link" onClick={() => openDetail(row)}>
            详情
          </Button>
          <Button size="small" type="link" onClick={() => openEdit(row)}>
            编辑
          </Button>
          <Popconfirm
            title={`确定将「${row.subject_name}」移出黑名单？`}
            onConfirm={() => handleRemove(row)}
          >
            <Button size="small" type="link" danger>
              移出
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <>
      {/* 筛选栏（均匀分布） */}
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, marginBottom: 16 }}>
        <Input
          placeholder="主体名称关键词"
          allowClear
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
          style={{ flex: '1.5 1 180px' }}
          onPressEnter={handleSearch}
        />
        <Select
          placeholder="风险等级"
          allowClear
          value={riskLevel}
          onChange={setRiskLevel}
          style={{ flex: '1 1 130px' }}
          options={[1, 2, 3, 4, 5].map((v) => ({
            value: v,
            label: LEVEL_TAGS[v]?.label || String(v),
          }))}
        />
        <Select
          placeholder="来源"
          allowClear
          value={source}
          onChange={setSource}
          style={{ flex: '1 1 130px' }}
          options={[
            { value: 'auto_analysis', label: '协同监管分析' },
            { value: 'manual', label: '人工' },
            { value: 'import', label: 'Excel导入' },
          ]}
        />
        <Select
          placeholder="状态"
          allowClear
          value={status}
          onChange={setStatus}
          style={{ flex: '1 1 110px' }}
          options={[
            { value: 1, label: '生效' },
            { value: 0, label: '已移出' },
          ]}
        />
        <Space style={{ marginLeft: 'auto' }}>
          <Button type="primary" onClick={handleSearch}>
            查询
          </Button>
          <Button onClick={handleReset}>重置</Button>
        </Space>
      </div>

      {/* 工具栏 */}
      <Space style={{ marginBottom: 16 }} wrap>
        <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
          新增
        </Button>
        <Button icon={<UploadOutlined />} onClick={openImport}>
          导入
        </Button>
        <Button icon={<DownloadOutlined />} onClick={handleExport}>
          导出
        </Button>
      </Space>

      {/* 黑名单抽样（分级比例随机抽样，附属能力） */}
      <ProCard title="黑名单抽样（分级比例随机抽样）" size="small" style={{ marginBottom: 16 }}>
        <Form
          form={sampleForm}
          layout="inline"
          style={{ display: 'flex', flexWrap: 'wrap', gap: 12, rowGap: 12, marginBottom: 8 }}
          initialValues={{ p1: 20, p2: 40, p3: 60, p4: 80, p5: 100, seed: 42 }}
        >
          <Form.Item label="Ⅰ级%" name="p1" style={{ flex: '1 1 110px', marginRight: 0 }}>
            <InputNumber min={0} max={100} precision={0} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="Ⅱ级%" name="p2" style={{ flex: '1 1 110px', marginRight: 0 }}>
            <InputNumber min={0} max={100} precision={0} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="Ⅲ级%" name="p3" style={{ flex: '1 1 110px', marginRight: 0 }}>
            <InputNumber min={0} max={100} precision={0} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="Ⅳ级%" name="p4" style={{ flex: '1 1 110px', marginRight: 0 }}>
            <InputNumber min={0} max={100} precision={0} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="Ⅴ级%" name="p5" style={{ flex: '1 1 110px', marginRight: 0 }}>
            <InputNumber min={0} max={100} precision={0} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="随机种子" name="seed" style={{ flex: '1 1 110px', marginRight: 0 }}>
            <InputNumber precision={0} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item style={{ marginLeft: 'auto', marginRight: 0 }}>
            <Button
              type="primary"
              icon={<RocketOutlined />}
              loading={sampling}
              disabled={sampling}
              onClick={handleSample}
            >
              执行抽样
            </Button>
          </Form.Item>
        </Form>
        <Typography.Text type="secondary">
          最近一次抽样：
          {lastSample
            ? `${lastSample.batch_no}（抽中 ${lastSample.count} 家）`
            : lastBatch
              ? `${lastBatch.batch_no}（${lastBatch.created_at ?? '-'}，抽中 ${lastBatch.sample_count} 家）`
              : '尚未执行'}
        </Typography.Text>
        {lastSample ? (
          <Space size={16} wrap style={{ marginLeft: 24 }}>
            {[1, 2, 3, 4, 5].map((lv) => (
              <span key={lv}>
                {LEVEL_TAGS[lv]?.label}
                {lastSample.pickedByLevel[lv] ?? 0}/{lastSample.quotas[lv] ?? 0}
              </span>
            ))}
          </Space>
        ) : null}
      </ProCard>

      {/* 五级统计卡（均匀分布占满一行） */}
      <Row gutter={16} style={{ marginBottom: 16 }}>
        {LEVEL_CARDS.map((card, idx) => (
          <Col key={card.level} flex="1 1 0" style={{ minWidth: 0 }}>
            <div
              style={{
                background: '#fff',
                borderRadius: 8,
                borderTop: `3px solid ${card.color}`,
                padding: '12px 16px',
              }}
            >
              <Statistic title={`${card.level} ${card.label}`} value={levelStats[idx + 1] ?? 0} />
            </div>
          </Col>
        ))}
      </Row>

      {/* 名单表格 */}
      <ResizableTable<BlacklistItem>
        rowKey="id"
        storageKey="watchlist-blacklist"
        loading={loading}
        columns={columns}
        dataSource={rows}
        pagination={{
          current: page,
          pageSize,
          total,
          showSizeChanger: true,
          showTotal: (t) => `共 ${t} 条`,
          onChange: (p, ps) => {
            setPage(p);
            setPageSize(ps);
            fetchList(p, ps);
          },
        }}
      />

      {/* 批量导入 Modal */}
      <Modal
        title="批量导入黑名单"
        width={640}
        open={importOpen}
        onCancel={() => setImportOpen(false)}
        footer={[
          <Button key="close" onClick={() => setImportOpen(false)}>
            关闭
          </Button>,
          <Button
            key="import"
            type="primary"
            loading={importing}
            disabled={!importFile}
            onClick={handleImport}
          >
            开始导入
          </Button>,
        ]}
      >
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <div>
            <Typography.Text strong>① 下载模板</Typography.Text>
            <div style={{ marginTop: 8 }}>
              <Button
                icon={<DownloadOutlined />}
                onClick={() => window.open(governanceListApi.blacklistImportTemplateUrl, '_blank')}
              >
                下载 Excel 模板
              </Button>
            </div>
          </div>
          <div>
            <Typography.Text strong>② 上传 Excel</Typography.Text>
            <div style={{ marginTop: 8 }}>
              <Upload
                accept=".xlsx"
                maxCount={1}
                fileList={importFile ? [{ uid: '1', name: importFile.name } as any] : []}
                beforeUpload={(file) => {
                  setImportFile(file as unknown as File);
                  setImportResult(null);
                  return false;
                }}
                onRemove={() => {
                  setImportFile(null);
                  setImportResult(null);
                }}
              >
                <Button icon={<UploadOutlined />}>选择 .xlsx 文件</Button>
              </Upload>
            </div>
          </div>
          {importResult ? (
            <Alert
              type={importResult.failed > 0 ? 'warning' : 'success'}
              showIcon
              message={`共 ${importResult.total} 行：新增 ${importResult.inserted} 条、更新 ${importResult.updated} 条、失败 ${importResult.failed} 条${importResult.duplicates ? `、重复合并 ${importResult.duplicates} 行` : ''}`}
            />
          ) : null}
          {importResult?.errors?.length ? (
            <Table
              rowKey={(r) => `${r.row}-${r.reason}`}
              size="small"
              pagination={false}
              dataSource={importResult.errors}
              columns={[
                { title: '行号', dataIndex: 'row', width: 80 },
                { title: '原因', dataIndex: 'reason' },
              ]}
              title={() => '失败明细'}
            />
          ) : null}
        </Space>
      </Modal>

      {/* 新增/编辑抽屉 */}
      <Drawer
        title={editing ? '编辑黑名单' : '新增黑名单'}
        width={420}
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        extra={
          <Button type="primary" loading={saving} onClick={handleSave}>
            保存
          </Button>
        }
      >
        <Form form={form} layout="vertical">
          <Form.Item
            label="主体名称"
            name="subject_name"
            rules={[{ required: true, message: '请输入主体名称' }]}
          >
            <Input placeholder="企业/个人/事件名称" maxLength={255} />
          </Form.Item>
          <Form.Item label="主体类型" name="subject_type">
            <Select
              options={[
                { value: 'COMPANY', label: '企业' },
                { value: 'PERSON', label: '个人' },
                { value: 'EVENT', label: '事件' },
              ]}
            />
          </Form.Item>
          <Form.Item label="风险等级" name="risk_level" rules={[{ required: true }]}>
            <Select
              options={[1, 2, 3, 4, 5].map((v) => ({
                value: v,
                label: `${LEVEL_TAGS[v]?.label || v} ${
                  ['低风险', '一般风险', '中等风险', '较高风险', '高风险'][v - 1] || ''
                }`,
              }))}
            />
          </Form.Item>
          <Form.Item label="风险评分" name="risk_score">
            <InputNumber min={0} max={1} step={0.01} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="纳入原因" name="reason">
            <Input.TextArea
              rows={3}
              maxLength={500}
              placeholder="风险传导核心主体 / 异常群体成员等"
            />
          </Form.Item>
          <Form.Item label="来源文件" name="source_file">
            <Input placeholder="如：处罚决定书.pdf" maxLength={255} />
          </Form.Item>
          <Form.Item label="来源" name="source">
            <Select
              options={[
                { value: 'manual', label: '人工' },
                { value: 'auto_analysis', label: '自动分析' },
                { value: 'import', label: '导入' },
              ]}
            />
          </Form.Item>
          <Form.Item label="状态" name="status">
            <Select
              options={[
                { value: 1, label: '生效' },
                { value: 0, label: '已移出' },
              ]}
            />
          </Form.Item>
        </Form>
      </Drawer>

      {/* 抽样确认弹窗：预览候选 → 剔除 → 确认导入样本库 */}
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

      {/* 主体详情抽屉：分析属性 + 工商基础 / 上市信息 / 股东信息 */}
      <BlacklistDetailDrawer
        open={detailOpen}
        row={detailRow}
        onClose={() => {
          setDetailOpen(false);
          setDetailRow(null);
        }}
      />
    </>
  );
};

export default BlackList;
