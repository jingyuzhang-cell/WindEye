import { DownloadOutlined, PlusOutlined, RocketOutlined, UploadOutlined } from '@ant-design/icons';
import { ProCard } from '@ant-design/pro-components';
import {
  Alert,
  App,
  Button,
  Drawer,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Select,
  Space,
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
  type MixedSamplingResponse,
  type SamplingBatchItem,
  type WhitelistImportResponse,
  type WhitelistItem,
} from '@/api/governanceList';
import SamplingConfirmModal, { type ConfirmSampleRow } from './SamplingConfirmModal';
import WhitelistDetailDrawer from './WhitelistDetailDrawer';

/**
 * 白名单管理
 * 真实名单 CRUD + 三张上市公司 Excel 导入（P5-2）。
 * 页面内嵌 PPS 风险加权抽样：抽取结果写入当前样本库白名单分区，并回流抽查次数。
 */
const WhiteList: React.FC = () => {
  const { message } = App.useApp();
  const [loading, setLoading] = useState(false);
  const [rows, setRows] = useState<WhitelistItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [keyword, setKeyword] = useState('');
  const [source, setSource] = useState<string | undefined>();
  const [status, setStatus] = useState<number | undefined>();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editing, setEditing] = useState<WhitelistItem | null>(null);
  const [saving, setSaving] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importing, setImporting] = useState(false);
  const [importResult, setImportResult] = useState<WhitelistImportResponse | null>(null);
  const [sortField, setSortField] = useState<string | undefined>();
  const [sortOrder, setSortOrder] = useState<string | undefined>();
  const [form] = Form.useForm();
  // 白名单 PPS 风险加权抽样
  const [sampling, setSampling] = useState(false);
  const [sampleForm] = Form.useForm();
  const [lastBatch, setLastBatch] = useState<SamplingBatchItem | null>(null);
  const [lastSample, setLastSample] = useState<{ batch_no: string; count: number } | null>(null);
  // 抽样两段式：预览（dry-run）→ 确认弹窗剔除 → 确认导入
  const [confirmLoading, setConfirmLoading] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [preview, setPreview] = useState<MixedSamplingResponse | null>(null);
  const lastParamsRef = useRef<Record<string, any>>({});
  // 主体详情抽屉（工商基础 / 上市信息 / 股东信息）
  const [detailOpen, setDetailOpen] = useState(false);
  const [detailRow, setDetailRow] = useState<WhitelistItem | null>(null);

  /** 最近一次白名单抽样批次（服务端筛选，只取最新一条） */
  useEffect(() => {
    samplingApi
      .batches({ sample_type: 'white', page: 1, pageSize: 1 })
      .then((resp) => setLastBatch(resp.data?.[0] ?? null))
      .catch(() => {});
  }, []);

  /** 执行 PPS 风险加权抽样（防重复提交：loading + disabled） */
  const handleSample = async () => {
    const values = await sampleForm.validateFields().catch(() => null);
    if (!values) return;
    const ratioPct = Number(values.ratio);
    if (!(ratioPct >= 0 && ratioPct <= 100)) {
      message.error('总体抽取比例必须在 0~100 之间');
      return;
    }
    // 两段式：先 dry-run 预览候选，弹窗剔除后确认导入
    const params = {
      blacklist: { level_ratio: {} },
      whitelist: { ratio: ratioPct / 100, min_coverage_ratio: 0, seed: values.seed ?? 42 },
    };
    lastParamsRef.current = params;
    setSampling(true);
    try {
      const resp = await samplingApi.previewMixed(params);
      if (!resp.success) throw new Error(resp.error || '白名单抽样预览失败');
      setPreview(resp);
      setModalOpen(true);
    } catch (err: any) {
      const detail = err?.data?.detail || err?.message || err;
      message.error(`抽样失败：${detail}`);
    } finally {
      setSampling(false);
    }
  };

  /** 确认导入：弹窗剔除后的最终样本覆盖刷新样本库（白名单分区）＋回流抽查次数 */
  const handleConfirmImport = async (confirmedRows: ConfirmSampleRow[]) => {
    setConfirmLoading(true);
    try {
      const params = lastParamsRef.current || {};
      const resp = await samplingApi.confirmMixed({
        items: confirmedRows.map((r) => ({
          subject_name: r.subject_name,
          subject_id: r.subject_id ?? null,
          subject_type: r.subject_type ?? null,
          source_type: r.source_type ?? 'white',
          risk_level: r.risk_level ?? null,
          weight: r.weight ?? null,
          sample_reason: r.selected_reason ?? null,
        })),
        black_level_ratio: params.blacklist?.level_ratio ?? null,
        white_ratio: params.whitelist?.ratio ?? 0,
        white_min_coverage: params.whitelist?.min_coverage_ratio ?? 0,
        seed: params.whitelist?.seed ?? null,
      });
      if (!resp.success) throw new Error(resp.error || '导入样本库失败');
      setLastSample({ batch_no: resp.batch_no ?? '', count: resp.white_count ?? 0 });
      setLastBatch({
        id: 0,
        batch_no: resp.batch_no ?? '',
        sample_type: 'white',
        sample_method: 'pps',
        sample_count: resp.white_count ?? 0,
        status: 'success',
        created_at: new Date().toLocaleString('zh-CN'),
      });
      message.success(
        `已导入样本库：白名单 ${resp.white_count} 个（批次 ${resp.batch_no}），被抽中主体已回流抽查次数`,
      );
      setModalOpen(false);
      setPreview(null);
      fetchList(page, pageSize); // 回流后刷新名单（sampled_times / last_checked_at）
    } catch (err: any) {
      const detail = err?.data?.detail || err?.message || err;
      message.error(`导入样本库失败：${detail}`);
    } finally {
      setConfirmLoading(false);
    }
  };

  const fetchList = async (p = page, ps = pageSize, sf = sortField, so = sortOrder) => {
    setLoading(true);
    try {
      const params: Record<string, any> = { page: p, pageSize: ps };
      if (keyword) params.keyword = keyword;
      if (source) params.source = source;
      if (status !== undefined) params.status = status;
      if (sf) {
        params.sort_by = sf;
        params.sortOrder = so || 'desc';
      }
      const resp = await governanceListApi.whitelist(params);
      setRows(resp.data || []);
      setTotal(resp.total || 0);
    } catch (err: any) {
      message.error(`查询白名单失败：${err?.message || err}`);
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
    setSource(undefined);
    setStatus(undefined);
    setPage(1);
    fetchList(1, pageSize);
  };

  const openCreate = () => {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({ subject_type: 'COMPANY', source: 'manual', status: 1, sampled_times: 0 });
    setDrawerOpen(true);
  };

  const openEdit = (row: WhitelistItem) => {
    setEditing(row);
    form.setFieldsValue({
      subject_name: row.subject_name,
      subject_type: row.subject_type || 'COMPANY',
      weight: row.weight,
      sampled_times: row.sampled_times ?? 0,
      reason: row.reason,
      source: row.source || 'manual',
      status: row.status ?? 1,
    });
    setDrawerOpen(true);
  };

  /** 打开主体详情抽屉（工商基础 / 上市信息 / 股东信息，内码优先按名称兜底） */
  const openDetail = (row: WhitelistItem) => {
    setDetailRow(row);
    setDetailOpen(true);
  };

  const handleSave = async () => {
    const values = await form.validateFields().catch(() => null);
    if (!values) return;
    setSaving(true);
    try {
      if (editing) {
        await governanceListApi.updateWhitelist(editing.id, values);
        message.success('白名单已更新');
      } else {
        await governanceListApi.createWhitelist(values);
        message.success('已加入白名单');
      }
      setDrawerOpen(false);
      fetchList(page, pageSize);
    } catch (err: any) {
      message.error(`保存失败：${err?.message || err}`);
    } finally {
      setSaving(false);
    }
  };

  const handleRemove = async (row: WhitelistItem) => {
    try {
      await governanceListApi.deleteWhitelist(row.id);
      message.success(`已移出白名单：${row.subject_name}`);
      fetchList(page, pageSize);
    } catch (err: any) {
      message.error(`移出失败：${err?.message || err}`);
    }
  };

  const handleExport = () => {
    const params: Record<string, any> = {};
    if (keyword) params.keyword = keyword;
    window.open(governanceListApi.whitelistExportUrl(params), '_blank');
  };

  /** 打开导入弹窗（模板下载 + 上传，与黑名单导入一致） */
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
      const resp = await governanceListApi.importWhitelistExcelFile(importFile);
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

  const columns: ColumnsType<WhitelistItem> = [
    {
      title: '主体',
      dataIndex: 'subject_name',
      width: 240,
      ellipsis: true,
      render: (v: string, row) => (
        <Typography.Link onClick={() => openDetail(row)} title="查看工商 / 上市 / 股东信息">
          {v}
        </Typography.Link>
      ),
    },
    {
      title: '历史抽查次数',
      dataIndex: 'sampled_times',
      width: 120,
      sorter: true,
      sortOrder: sortField === 'sampled_times' ? (sortOrder === 'asc' ? 'ascend' : sortOrder === 'desc' ? 'descend' : null) : null,
    },
    {
      title: '最近检查时间',
      dataIndex: 'last_checked_at',
      width: 170,
      sorter: true,
      sortOrder: sortField === 'last_checked_at' ? (sortOrder === 'asc' ? 'ascend' : sortOrder === 'desc' ? 'descend' : null) : null,
      render: (v: string | null) => v || '-',
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 90,
      render: (v: number) => (v === 0 ? <Tag>已移出</Tag> : <Tag color="green">生效</Tag>),
    },
    {
      title: '操作',
      key: 'action',
      width: 190,
      render: (_, row) => (
        <Space size={4}>
          <Button size="small" type="link" onClick={() => openDetail(row)}>
            详情
          </Button>
          <Button size="small" type="link" onClick={() => openEdit(row)}>
            编辑
          </Button>
          <Popconfirm
            title={`确定将「${row.subject_name}」移出白名单？`}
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
          placeholder="来源"
          allowClear
          value={source}
          onChange={setSource}
          style={{ flex: '1 1 130px' }}
          options={[
            { value: 'auto_analysis', label: '自动分析' },
            { value: 'manual', label: '人工' },
            { value: 'import', label: '导入' },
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
      <Space style={{ marginBottom: 16 }}>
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

      {/* 白名单抽样（PPS 风险加权，附属能力） */}
      <ProCard title="白名单抽样（PPS 风险加权）" size="small" style={{ marginBottom: 16 }}>
        <Form
          form={sampleForm}
          layout="inline"
          style={{ display: 'flex', flexWrap: 'wrap', gap: 12, rowGap: 12, marginBottom: 8 }}
          initialValues={{ ratio: 10, seed: 42 }}
        >
          <Form.Item label="总体抽取比例（%）" name="ratio" style={{ flex: '1 1 180px', marginRight: 0 }}>
            <InputNumber min={0} max={100} precision={0} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="随机种子" name="seed" style={{ flex: '1 1 140px', marginRight: 0 }}>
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
            ? `${lastSample.batch_no}（抽中 ${lastSample.count} 家，抽查次数已回流）`
            : lastBatch
              ? `${lastBatch.batch_no}（${lastBatch.created_at ?? '-'}，抽中 ${lastBatch.sample_count} 家）`
              : '尚未执行'}
        </Typography.Text>
      </ProCard>

      {/* 名单表格 */}
      <ResizableTable<WhitelistItem>
        rowKey="id"
        storageKey="watchlist-whitelist"
        loading={loading}
        columns={columns}
        dataSource={rows}
        onChange={(_pag: any, _filters: any, sorter: any) => {
          const sf = sorter?.order ? sorter.field : undefined;
          const so = sorter?.order === 'ascend' ? 'asc' : sorter?.order === 'descend' ? 'desc' : undefined;
          setSortField(sf);
          setSortOrder(so);
          fetchList(1, pageSize, sf, so);
        }}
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
        title="批量导入白名单"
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
                onClick={() => window.open(governanceListApi.whitelistImportTemplateUrl, '_blank')}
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
        title={editing ? '编辑白名单' : '新增白名单'}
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
          <Form.Item label="权重（PPS 风险加权）" name="weight">
            <InputNumber min={0} max={1} step={0.01} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="历史抽查次数" name="sampled_times">
            <InputNumber min={0} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="纳入原因" name="reason">
            <Input.TextArea rows={3} maxLength={500} placeholder="低风险优质主体 / 抽样豁免对象等" />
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

      {/* 主体详情抽屉：工商基础 / 上市信息 / 股东信息 */}
      <WhitelistDetailDrawer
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

export default WhiteList;
