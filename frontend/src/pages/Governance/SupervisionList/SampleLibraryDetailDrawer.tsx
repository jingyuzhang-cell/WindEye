import { Card, Descriptions, Drawer, Space, Spin, Tag, Typography } from 'antd';
import React, { useCallback, useEffect, useState } from 'react';
import {
  samplingApi,
  type SampleLibraryDetailResponse,
  type SampleLibraryItem,
} from '@/api/governanceList';
import SubjectProfileTabs, { type SubjectProfileDetail } from './SubjectProfileTabs';

const { Text } = Typography;

interface SampleLibraryDetailDrawerProps {
  open: boolean;
  /** 当前查看的样本行（null 时不请求） */
  row: SampleLibraryItem | null;
  onClose: () => void;
}

/** 风险等级徽标 */
const LEVEL_META: Record<number, { color: string; label: string }> = {
  1: { color: 'green', label: 'Ⅰ级 · 低风险' },
  2: { color: 'blue', label: 'Ⅱ级 · 一般风险' },
  3: { color: 'gold', label: 'Ⅲ级 · 中等风险' },
  4: { color: 'orange', label: 'Ⅳ级 · 较高风险' },
  5: { color: 'red', label: 'Ⅴ级 · 高风险' },
};

/**
 * 当前抽样样本库主体详情抽屉：
 * 顶部展示抽样信息（来源名单 / 风险等级 / 权重 / 抽样原因 / 抽样时间），
 * 下方复用 SubjectProfileTabs 展示工商基础 / 上市信息 / 股东信息。
 */
const SampleLibraryDetailDrawer: React.FC<SampleLibraryDetailDrawerProps> = ({
  open,
  row,
  onClose,
}) => {
  const [loading, setLoading] = useState(false);
  const [detail, setDetail] = useState<SampleLibraryDetailResponse | null>(null);

  const rowId = row?.id;

  useEffect(() => {
    if (!open || !rowId) return;
    let cancelled = false;
    setLoading(true);
    samplingApi
      .sampleLibraryDetail(rowId)
      .then((resp) => {
        if (cancelled) return;
        setDetail(resp?.success ? resp : null);
      })
      .catch(() => {
        if (!cancelled) setDetail(null);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, rowId]);

  const fetchShareholders = useCallback(
    async (page: number, pageSize: number) => {
      if (!rowId) return;
      try {
        const resp = await samplingApi.sampleLibraryShareholders(rowId, { page, pageSize });
        setDetail((prev) =>
          prev
            ? {
                ...prev,
                shareholders: {
                  total: resp?.total ?? 0,
                  page: resp?.page ?? page,
                  pageSize: resp?.pageSize ?? pageSize,
                  items: resp?.items ?? [],
                },
              }
            : prev,
        );
      } catch {
        /* 保持原数据 */
      }
    },
    [rowId],
  );

  const sample = detail?.sample ?? null;
  const sourceIsBlack = (sample?.source_type ?? row?.source_type) === 'black';
  const level = sample?.risk_level ?? row?.risk_level ?? null;

  const summaryItems = [
    {
      key: 'source_type',
      label: '来源名单',
      children: sourceIsBlack ? <Tag color="red">黑名单抽样</Tag> : <Tag color="green">白名单抽样</Tag>,
    },
    {
      key: 'risk_level',
      label: '风险等级',
      children: level ? (
        <Tag color={LEVEL_META[level]?.color ?? 'default'}>{LEVEL_META[level]?.label ?? `${level}级`}</Tag>
      ) : (
        <Text type="secondary">-</Text>
      ),
    },
    {
      key: 'weight',
      label: 'PPS 权重',
      children: sample?.weight ?? row?.weight ?? '-',
    },
    {
      key: 'sample_time',
      label: '抽样时间',
      children: sample?.sample_time || row?.sample_time || '-',
    },
    {
      key: 'inner_code',
      label: '企业内码',
      children: detail?.resolved_inner_code || <Text type="secondary">-（非上市公司或未匹配）</Text>,
    },
    {
      key: 'sample_reason',
      label: '抽样原因',
      span: 2,
      children: sample?.sample_reason || row?.sample_reason || '-',
    },
  ];

  const profileDetail: SubjectProfileDetail | null = detail
    ? {
        basic: detail.basic,
        listings: detail.listings,
        listings_total: detail.listings_total,
        shareholders: detail.shareholders,
      }
    : null;

  return (
    <Drawer
      title="样本主体详情"
      width={820}
      open={open}
      onClose={onClose}
      destroyOnHidden
      styles={{ body: { paddingTop: 12 } }}
    >
      <Spin spinning={loading}>
        {sample || row ? (
          <Card size="small" style={{ marginBottom: 12 }}>
            <Space direction="vertical" size={8} style={{ width: '100%' }}>
              <Text strong style={{ fontSize: 16 }}>
                {sample?.subject_name || row?.subject_name}
              </Text>
              <Descriptions
                column={2}
                size="small"
                items={summaryItems}
                styles={{ label: { width: 110 } }}
              />
            </Space>
          </Card>
        ) : null}
        <SubjectProfileTabs
          detail={profileDetail}
          onFetchShareholders={fetchShareholders}
          listingEmptyText="该主体暂无上市信息"
        />
      </Spin>
    </Drawer>
  );
};

export default SampleLibraryDetailDrawer;
