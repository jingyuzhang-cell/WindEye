import { DownloadOutlined, ReloadOutlined } from '@ant-design/icons';
import {
  App,
  Button,
  Col,
  Input,
  Row,
  Select,
  Space,
  Statistic,
  Tag,
  Typography,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import React, { useCallback, useEffect, useState } from 'react';
import ResizableTable from '@/components/ResizableTable';
import {
  samplingApi,
  type SampleLibraryItem,
} from '@/api/governanceList';
import SampleLibraryDetailDrawer from './SampleLibraryDetailDrawer';

const LEVEL_TAGS: Record<number, { color: string; label: string }> = {
  1: { color: 'green', label: 'Ⅰ级' },
  2: { color: 'blue', label: 'Ⅱ级' },
  3: { color: 'gold', label: 'Ⅲ级' },
  4: { color: 'orange', label: 'Ⅳ级' },
  5: { color: 'red', label: 'Ⅴ级' },
};

function exportCsv(filename: string, header: string[], rows: (string | number | null)[][]) {
  const csv =
    '\ufeff' +
    [header, ...rows]
      .map((row) => row.map((c) => `"${String(c ?? '').replace(/"/g, '""')}"`).join(','))
      .join('\n');
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

/**
 * 当前抽样样本库（只读展示）
 * 抽样能力已迁移至「黑名单管理」（分级比例）与「白名单管理」（PPS 风险加权）；
 * 本页只读展示最近抽取的样本：统计 + 列表 + 筛选/排序/导出。
 */
const SampleLibrary: React.FC = () => {
  const { message } = App.useApp();
  const [loading, setLoading] = useState(false);
  const [rows, setRows] = useState<SampleLibraryItem[]>([]);
  const [total, setTotal] = useState(0);
  const [stats, setStats] = useState<{
    black_count: number;
    white_count: number;
    sample_time: string | null;
    black_sample_time?: string | null;
    white_sample_time?: string | null;
  }>({ black_count: 0, white_count: 0, sample_time: null });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [sourceType, setSourceType] = useState<string | undefined>();
  const [keyword, setKeyword] = useState('');
  const [sortField, setSortField] = useState<string | undefined>();
  const [sortOrder, setSortOrder] = useState<string | undefined>();
  // 主体详情抽屉（工商基础 / 上市信息 / 股东信息）
  const [detailOpen, setDetailOpen] = useState(false);
  const [detailRow, setDetailRow] = useState<SampleLibraryItem | null>(null);

  /** 打开样本主体详情抽屉 */
  const openDetail = (row: SampleLibraryItem) => {
    setDetailRow(row);
    setDetailOpen(true);
  };

  const fetchLibrary = useCallback(
    async (p = page, ps = pageSize, st = sourceType, kw = keyword, sf = sortField, so = sortOrder) => {
      setLoading(true);
      try {
        const params: Record<string, any> = { page: p, pageSize: ps };
        if (st) params.source_type = st;
        if (kw) params.keyword = kw;
        if (sf) {
          params.sort_by = sf;
          params.sortOrder = so || 'desc';
        }
        const resp = await samplingApi.sampleLibrary(params);
        setRows(resp.data || []);
        setTotal(resp.total || 0);
        setStats(resp.stats || { black_count: 0, white_count: 0, sample_time: null });
      } catch {
        message.error('加载当前样本库失败');
      } finally {
        setLoading(false);
      }
    },
    [message, page, pageSize, sourceType, keyword, sortField, sortOrder],
  );

  useEffect(() => {
    fetchLibrary(1, 20);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleExport = () => {
    exportCsv(
      '当前监管样本库.csv',
      ['主体', '来源名单', '风险等级', '权重', '生成时间'],
      rows.map((r) => [
        r.subject_name,
        r.source_type === 'black' ? '黑名单' : '白名单',
        r.risk_level ? LEVEL_TAGS[r.risk_level]?.label || String(r.risk_level) : '',
        r.weight ?? '',
        r.sample_time || '',
      ]),
    );
  };

  const columns: ColumnsType<SampleLibraryItem> = [
    {
      title: '主体',
      dataIndex: 'subject_name',
      width: 220,
      ellipsis: true,
      render: (v: string, row) => (
        <Typography.Link onClick={() => openDetail(row)} title="查看工商 / 上市 / 股东信息">
          {v}
        </Typography.Link>
      ),
    },
    {
      title: '来源名单',
      dataIndex: 'source_type',
      width: 100,
      render: (v: string) => (v === 'black' ? <Tag color="red">黑名单</Tag> : <Tag color="green">白名单</Tag>),
    },
    {
      title: '风险等级',
      dataIndex: 'risk_level',
      width: 90,
      sorter: true,
      sortOrder: sortField === 'risk_level' ? (sortOrder === 'asc' ? 'ascend' : sortOrder === 'desc' ? 'descend' : null) : null,
      render: (v: number | null) => {
        if (!v) return '-';
        const meta = LEVEL_TAGS[v] || { color: 'default', label: String(v) };
        return <Tag color={meta.color}>{meta.label}</Tag>;
      },
    },
    { title: '生成时间', dataIndex: 'sample_time', width: 170 },
    {
      title: '操作',
      key: 'action',
      width: 80,
      render: (_, row) => (
        <Button size="small" type="link" onClick={() => openDetail(row)}>
          详情
        </Button>
      ),
    },
  ];

  return (
    <div style={{ padding: 16, background: '#fff', borderRadius: 8, border: '1px solid #f0f0f0' }}>
      {/* 当前样本库统计 */}
      <Row gutter={16} style={{ marginBottom: 16 }}>
        <Col flex="1 1 0" style={{ minWidth: 0 }}>
          <div style={{ background: '#fafafa', borderTop: '3px solid #1890ff', borderRadius: 8, padding: '12px 16px' }}>
            <Statistic title="当前样本数量" value={total} />
          </div>
        </Col>
        <Col flex="1 1 0" style={{ minWidth: 0 }}>
          <div style={{ background: '#fafafa', borderTop: '3px solid #f5222d', borderRadius: 8, padding: '12px 16px' }}>
            <Statistic title="黑名单样本" value={stats.black_count} />
          </div>
        </Col>
        <Col flex="1 1 0" style={{ minWidth: 0 }}>
          <div style={{ background: '#fafafa', borderTop: '3px solid #52c41a', borderRadius: 8, padding: '12px 16px' }}>
            <Statistic title="白名单样本" value={stats.white_count} />
          </div>
        </Col>
        <Col flex="1 1 0" style={{ minWidth: 0 }}>
          <div style={{ background: '#fafafa', borderTop: '3px solid #faad14', borderRadius: 8, padding: '12px 16px' }}>
            <Typography.Text type="secondary" style={{ display: 'block', marginBottom: 4 }}>
              最近更新
            </Typography.Text>
            <Typography.Text style={{ fontSize: 13 }}>
              黑名单：{stats.black_sample_time || '-'}
              <br />
              白名单：{stats.white_sample_time || '-'}
            </Typography.Text>
          </div>
        </Col>
      </Row>

      {/* 当前监管样本（只读，筛选行均匀分布） */}
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, marginBottom: 12 }}>
        <Select
          placeholder="来源名单"
          allowClear
          value={sourceType}
          onChange={setSourceType}
          style={{ flex: '0 1 130px' }}
          options={[
            { value: 'black', label: '黑名单' },
            { value: 'white', label: '白名单' },
          ]}
        />
        <Input
          placeholder="主体名称关键词"
          allowClear
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
          style={{ flex: '1 1 180px' }}
          onPressEnter={() => fetchLibrary(1, pageSize)}
        />
        <Space style={{ marginLeft: 'auto' }}>
          <Button type="primary" onClick={() => fetchLibrary(1, pageSize)}>
            查询
          </Button>
          <Button onClick={() => {
            setSourceType(undefined);
            setKeyword('');
            fetchLibrary(1, pageSize, undefined, '');
          }}>
            重置
          </Button>
          <Button icon={<ReloadOutlined />} onClick={() => fetchLibrary()}>
            刷新
          </Button>
          <Button icon={<DownloadOutlined />} onClick={handleExport}>
            导出样本
          </Button>
        </Space>
      </div>
      <ResizableTable<SampleLibraryItem>
        rowKey="id"
        storageKey="watchlist-sample"
        loading={loading}
        columns={columns}
        dataSource={rows}
        onChange={(_pag: any, _filters: any, sorter: any) => {
          const sf = sorter?.order ? sorter.field : undefined;
          const so = sorter?.order === 'ascend' ? 'asc' : sorter?.order === 'descend' ? 'desc' : undefined;
          setSortField(sf);
          setSortOrder(so);
          fetchLibrary(1, pageSize, undefined, undefined, sf, so);
        }}
        pagination={{
          current: page,
          pageSize,
          total,
          showSizeChanger: true,
          showTotal: (t) => `当前样本库共 ${t} 条`,
          onChange: (p, ps) => {
            setPage(p);
            setPageSize(ps);
            fetchLibrary(p, ps);
          },
        }}
        locale={{ emptyText: '当前样本库为空，请在黑/白名单管理页执行抽样' }}
      />

      {/* 样本主体详情抽屉：抽样信息 + 工商基础 / 上市信息 / 股东信息 */}
      <SampleLibraryDetailDrawer
        open={detailOpen}
        row={detailRow}
        onClose={() => {
          setDetailOpen(false);
          setDetailRow(null);
        }}
      />
    </div>
  );
};

export default SampleLibrary;
