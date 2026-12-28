import { App, Button, Modal, Space, Statistic, Table, Tag, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import React, { useEffect, useMemo, useState } from 'react';
import type { MixedSamplingResponse, SamplingResultItem } from '@/api/governanceList';

const { Text } = Typography;

export interface ConfirmSampleRow extends SamplingResultItem {
  /** 来源：black / white */
  source_type?: string;
  /** 预览结果内部 key（剔除/恢复用） */
  _key: string;
  /** 是否被剔除 */
  removed?: boolean;
}

interface SamplingConfirmModalProps {
  open: boolean;
  /** 抽样预览结果（dry-run） */
  preview: MixedSamplingResponse | null;
  loading: boolean;
  onCancel: () => void;
  onConfirm: (confirmedRows: ConfirmSampleRow[]) => void;
}

/** 风险等级徽标（黑名单 1~5 级） */
const RISK_LEVEL_META: Record<number, { color: string; label: string }> = {
  1: { color: 'green', label: 'Ⅰ级 · 低风险' },
  2: { color: 'blue', label: 'Ⅱ级 · 一般风险' },
  3: { color: 'orange', label: 'Ⅲ级 · 较高风险' },
  4: { color: 'red', label: 'Ⅳ级 · 高风险' },
  5: { color: 'magenta', label: 'Ⅴ级 · 严重风险' },
};

/**
 * 抽样结果确认弹窗：
 * - 抽样（dry-run）后展示候选样本，支持逐行剔除 / 恢复；
 * - 确认后仅保留未剔除行导入样本库（覆盖刷新）。
 */
const SamplingConfirmModal: React.FC<SamplingConfirmModalProps> = ({
  open,
  preview,
  loading,
  onCancel,
  onConfirm,
}) => {
  const { message } = App.useApp();
  const [rows, setRows] = useState<ConfirmSampleRow[]>([]);

  // 预览结果变化时重建行（每次抽样新结果）
  useEffect(() => {
    if (!preview?.results) {
      setRows([]);
      return;
    }
    setRows(
      preview.results.map((r, idx) => {
        const anyR = r as any;
        return {
          ...r,
          source_type: r.source_type ?? anyR.source_type ?? 'black',
          selected_reason: r.selected_reason ?? anyR.sample_reason,
          _key: `${(r.source_type ?? anyR.source_type) ?? 'x'}-${idx}-${r.subject_name}`,
          removed: false,
        };
      }),
    );
  }, [preview]);

  const keptRows = useMemo(() => rows.filter((r) => !r.removed), [rows]);
  const removedCount = rows.length - keptRows.length;

  const toggleRemove = (key: string) => {
    setRows((prev) =>
      prev.map((r) => (r._key === key ? { ...r, removed: !r.removed } : r)),
    );
  };

  const handleConfirm = () => {
    if (keptRows.length === 0) {
      message.warning('请至少保留一个样本再导入');
      return;
    }
    onConfirm(keptRows);
  };

  const columns: ColumnsType<ConfirmSampleRow> = [
    {
      title: '主体',
      dataIndex: 'subject_name',
      width: 220,
      render: (v: string, row) => (
        <Text delete={row.removed} type={row.removed ? 'secondary' : undefined}>
          {v}
        </Text>
      ),
    },
    {
      title: '类型',
      dataIndex: 'subject_type',
      width: 100,
      render: (v: string | null) => v || '-',
    },
    {
      title: '来源',
      dataIndex: 'source_type',
      width: 90,
      render: (v: string | undefined) =>
        v === 'white' ? <Tag color="cyan">白名单</Tag> : <Tag color="volcano">黑名单</Tag>,
    },
    {
      title: '风险等级',
      dataIndex: 'risk_level',
      width: 140,
      render: (v: number | null) => {
        if (v == null) return '-';
        const meta = RISK_LEVEL_META[v] || { color: 'default', label: `${v}级` };
        return <Tag color={meta.color}>{meta.label}</Tag>;
      },
    },
    {
      title: '权重 / 概率',
      width: 110,
      render: (_, row) =>
        row.weight != null ? Number(row.weight).toFixed(3) : row.probability != null ? `${Number(row.probability * 100).toFixed(0)}%` : '-',
    },
    { title: '抽样原因', dataIndex: 'selected_reason', ellipsis: true },
    {
      title: '操作',
      key: 'action',
      width: 90,
      render: (_, row) => (
        <Button
          size="small"
          type={row.removed ? 'default' : 'link'}
          danger={!row.removed}
          onClick={() => toggleRemove(row._key)}
        >
          {row.removed ? '恢复' : '剔除'}
        </Button>
      ),
    },
  ];

  return (
    <Modal
      open={open}
      width={960}
      title="抽样结果确认"
      okText={`确认导入样本库（${keptRows.length}）`}
      cancelText="取消"
      onOk={handleConfirm}
      onCancel={onCancel}
      confirmLoading={loading}
      maskClosable={false}
      destroyOnHidden
    >
      {preview ? (
        <>
          <Space size="large" style={{ marginBottom: 16 }} wrap>
            <Statistic title="黑名单样本" value={preview.black_count ?? 0} valueStyle={{ color: '#cf1322' }} />
            <Statistic title="白名单样本" value={preview.white_count ?? 0} valueStyle={{ color: '#08979c' }} />
            <Statistic title="抽样合计" value={preview.total ?? 0} />
            <Statistic
              title="将导入"
              value={keptRows.length}
              valueStyle={{ color: removedCount > 0 ? '#fa8c16' : '#52c41a' }}
            />
            <Statistic title="已剔除" value={removedCount} valueStyle={{ color: removedCount > 0 ? '#fa8c16' : undefined }} />
          </Space>
          {preview.batch_no ? (
            <div style={{ marginBottom: 8 }}>
              <Text type="secondary" style={{ fontSize: 12 }}>
                批次：{preview.batch_no} · 抽样时间：{preview.sample_time}
              </Text>
            </div>
          ) : null}
          <Table<ConfirmSampleRow>
            rowKey="_key"
            size="small"
            columns={columns}
            dataSource={rows}
            rowClassName={(row) => (row.removed ? 'ant-table-row-removed' : '')}
            pagination={{ pageSize: 10, showSizeChanger: false, showTotal: (t) => `共 ${t} 条` }}
            locale={{ emptyText: '暂无抽样候选' }}
          />
          <Text type="secondary" style={{ fontSize: 12 }}>
            剔除的样本不会导入样本库；确认导入将覆盖刷新当前样本库。
          </Text>
        </>
      ) : (
        <Text type="secondary">暂无抽样结果。</Text>
      )}
    </Modal>
  );
};

export default SamplingConfirmModal;
