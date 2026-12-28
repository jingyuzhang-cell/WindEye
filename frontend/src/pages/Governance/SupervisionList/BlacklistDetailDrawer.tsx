import { Card, Descriptions, Drawer, Space, Spin, Tag, Tooltip, Typography } from 'antd';
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  governanceListApi,
  type BlacklistDetailResponse,
  type BlacklistItem,
} from '@/api/governanceList';
import SubjectProfileTabs from './SubjectProfileTabs';

const { Text } = Typography;

interface BlacklistDetailDrawerProps {
  open: boolean;
  /** 当前查看的黑名单行（null 时不请求） */
  row: BlacklistItem | null;
  onClose: () => void;
}

/** 风险等级徽标 */
const RISK_META: Record<number, { color: string; label: string }> = {
  1: { color: 'green', label: 'Ⅰ级 · 低风险' },
  2: { color: 'blue', label: 'Ⅱ级 · 一般风险' },
  3: { color: 'gold', label: 'Ⅲ级 · 中等风险' },
  4: { color: 'orange', label: 'Ⅳ级 · 较高风险' },
  5: { color: 'red', label: 'Ⅴ级 · 高风险' },
};

/** 来源标签 */
const SOURCE_META: Record<string, { color: string; label: string }> = {
  manual: { color: 'gold', label: '人工录入' },
  auto_analysis: { color: 'blue', label: '协同监管分析' },
  import: { color: 'cyan', label: 'Excel导入' },
};

/** 分析属性优先展示顺序（其余归入其后） */
const ATTR_PRIORITY = [
  'inner_code', 'ORGNUM', 'CREDIT_CODE', 'STATUS', 'COMPANY_NM', 'PERSON_NM',
  'WARNING_NUM', 'RISK_INFO', 'REG_CAPITAL', 'legal_person', 'ESTABLISH_DATE',
  'entity_type', 'labels',
];

/**
 * 黑名单主体详情抽屉：
 * - Tab1 分析属性（blacklist.source_attributes：协同监管分析产出的全部属性快照）
 * - Tab2~4 工商基础信息 / 上市信息 / 股东信息（公共 SubjectProfileTabs）
 */
const BlacklistDetailDrawer: React.FC<BlacklistDetailDrawerProps> = ({ open, row, onClose }) => {
  const [loading, setLoading] = useState(false);
  const [detail, setDetail] = useState<BlacklistDetailResponse | null>(null);
  const [activeTab, setActiveTab] = useState('analysis');

  const rowId = row?.id;

  useEffect(() => {
    if (!open || !rowId) return;
    let cancelled = false;
    setLoading(true);
    setActiveTab('analysis');
    governanceListApi
      .blacklistDetail(rowId)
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
        const resp = await governanceListApi.blacklistShareholders(rowId, { page, pageSize });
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

  const base = detail?.blacklist ?? null;
  const attrs = base?.source_attributes ?? {};

  /** 分析属性 Descriptions 行 */
  const attrItems = useMemo(() => {
    const items: { key: string; label: string; children: React.ReactNode }[] = [];
    const entries = Object.entries(attrs);
    if (!entries.length) return items;
    const renderValue = (v: any) => {
      if (v == null || v === '') return <Text type="secondary">-</Text>;
      const text = Array.isArray(v) ? v.join('、') : String(v);
      if (text.length > 120) {
        return (
          <Tooltip title={text}>
            <Text style={{ whiteSpace: 'normal' }}>{text.slice(0, 120)}…</Text>
          </Tooltip>
        );
      }
      return text;
    };
    const used = new Set<string>();
    ATTR_PRIORITY.forEach((key) => {
      if (key in attrs) {
        used.add(key);
        items.push({ key, label: key, children: renderValue(attrs[key]) });
      }
    });
    entries.forEach(([k, v]) => {
      if (used.has(k)) return;
      items.push({ key: `other-${k}`, label: k, children: renderValue(v) });
    });
    return items;
  }, [attrs]);

  /** 名单与分析摘要 */
  const summaryItems = useMemo(() => {
    if (!base) return [] as { key: string; label: string; children: React.ReactNode }[];
    const level = RISK_META[base.risk_level] || { color: 'default', label: `${base.risk_level}级` };
    const src = SOURCE_META[base.source ?? ''] || { color: 'default', label: base.source || '-' };
    return [
      { key: 'risk_level', label: '风险等级', children: <Tag color={level.color}>{level.label}</Tag> },
      { key: 'risk_score', label: '风险评分', children: base.risk_score ?? '-' },
      { key: 'source', label: '来源', children: <Tag color={src.color}>{src.label}</Tag> },
      { key: 'status', label: '状态', children: base.status === 0 ? '已移出' : '生效' },
      { key: 'community_score', label: '群体异常得分', children: base.community_score ?? '-' },
      { key: 'transmission_score', label: '传导路径得分', children: base.transmission_score ?? '-' },
      {
        key: 'inner_code',
        label: '企业内码',
        children: base.inner_code || detail?.resolved_inner_code || '-',
      },
      { key: 'analysis_id', label: '来源分析 ID', children: base.analysis_id || '-' },
      {
        key: 'algorithm_version',
        label: '算法/阈值版本',
        children: `${base.algorithm_version || '-'} / ${base.threshold_version || '-'}`,
      },
      { key: 'reason', label: '纳入原因', children: base.reason || '-' },
      { key: 'evidence_summary', label: '证据摘要', span: 2, children: base.evidence_summary || '-' },
      { key: 'check_count', label: '累计检查次数', children: base.check_count ?? 0 },
      { key: 'last_checked_at', label: '最近检查时间', children: base.last_checked_at || '-' },
      { key: 'created_at', label: '纳入时间', children: base.created_at || '-' },
      { key: 'updated_at', label: '更新时间', children: base.updated_at || '-' },
    ];
  }, [base, detail?.resolved_inner_code]);

  const analysisTab = {
    key: 'analysis',
    label: `分析属性${attrItems.length ? `（${attrItems.length}）` : ''}`,
    children: attrItems.length ? (
      <Descriptions
        column={2}
        size="small"
        bordered
        items={attrItems}
        styles={{ label: { width: 170 } }}
      />
    ) : (
      <Space direction="vertical" style={{ padding: '32px 0', width: '100%' }} align="center">
        <Text type="secondary">
          该主体无分析属性快照（人工录入或 Excel 导入的主体通常没有；协同监管分析导入的会带完整属性）
        </Text>
      </Space>
    ),
  };

  return (
    <Drawer
      title="黑名单主体详情"
      width={820}
      open={open}
      onClose={onClose}
      destroyOnHidden
      styles={{ body: { paddingTop: 12 } }}
    >
      <Spin spinning={loading}>
        {base ? (
          <Card size="small" style={{ marginBottom: 12 }}>
            <Space direction="vertical" size={8} style={{ width: '100%' }}>
              <Space size={8} wrap>
                <Text strong style={{ fontSize: 16 }}>
                  {base.subject_name}
                </Text>
                {base.subject_type ? <Tag>{base.subject_type}</Tag> : null}
              </Space>
              <Descriptions
                column={2}
                size="small"
                items={summaryItems}
                styles={{ label: { width: 120 } }}
              />
            </Space>
          </Card>
        ) : null}

        <SubjectProfileTabs
          detail={
            detail
              ? {
                  basic: detail.basic,
                  listings: detail.listings,
                  listings_total: detail.listings_total,
                  shareholders: detail.shareholders,
                }
              : null
          }
          leadingTabs={[analysisTab]}
          activeKey={activeTab}
          onActiveKeyChange={setActiveTab}
          onFetchShareholders={fetchShareholders}
        />
      </Spin>
    </Drawer>
  );
};

export default BlacklistDetailDrawer;
