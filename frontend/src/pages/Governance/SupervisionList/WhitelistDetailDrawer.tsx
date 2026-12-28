import { Card, Col, Drawer, Row, Space, Spin, Tag, Typography } from 'antd';
import React, { useCallback, useEffect, useState } from 'react';
import {
  governanceListApi,
  type WhitelistDetailResponse,
  type WhitelistItem,
} from '@/api/governanceList';
import SubjectProfileTabs from './SubjectProfileTabs';

const { Text } = Typography;

interface WhitelistDetailDrawerProps {
  open: boolean;
  /** 当前查看的白名单行（null 时不请求） */
  row: WhitelistItem | null;
  onClose: () => void;
}

/**
 * 白名单主体详情抽屉：
 * 概览卡（证券代码 / 企业内码 / PPS 权重 / 抽查次数 / 最近检查 / 纳入原因）
 * + 工商基础信息 / 上市信息 / 股东信息（公共 SubjectProfileTabs）。
 */
const WhitelistDetailDrawer: React.FC<WhitelistDetailDrawerProps> = ({ open, row, onClose }) => {
  const [loading, setLoading] = useState(false);
  const [detail, setDetail] = useState<WhitelistDetailResponse | null>(null);

  const rowId = row?.id;

  useEffect(() => {
    if (!open || !rowId) return;
    let cancelled = false;
    setLoading(true);
    governanceListApi
      .whitelistDetail(rowId)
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
        const resp = await governanceListApi.whitelistShareholders(rowId, { page, pageSize });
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

  const base = detail?.whitelist ?? null;

  return (
    <Drawer
      title="白名单主体详情"
      width={820}
      open={open}
      onClose={onClose}
      destroyOnHidden
      styles={{ body: { paddingTop: 12 } }}
    >
      <Spin spinning={loading}>
        {base ? (
          <Card size="small" style={{ marginBottom: 12 }}>
            <Space direction="vertical" size={6} style={{ width: '100%' }}>
              <Space size={8} wrap>
                <Text strong style={{ fontSize: 16 }}>
                  {base.subject_name}
                </Text>
                {base.stock_code ? <Tag color="blue">{base.stock_code}</Tag> : null}
                {base.inner_code ? (
                  <Tag>内码 {base.inner_code}</Tag>
                ) : (
                  <Tag color="orange">无企业内码（按名称匹配）</Tag>
                )}
              </Space>
              <Row gutter={16}>
                <Col span={8}>
                  <Text type="secondary">PPS 权重：</Text>
                  {base.weight ?? '-'}
                </Col>
                <Col span={8}>
                  <Text type="secondary">历史抽查次数：</Text>
                  {base.sampled_times ?? 0}
                </Col>
                <Col span={8}>
                  <Text type="secondary">最近检查：</Text>
                  {base.last_checked_at || '-'}
                </Col>
              </Row>
              <div>
                <Text type="secondary">纳入原因：</Text>
                {base.reason || '-'}
              </div>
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
          onFetchShareholders={fetchShareholders}
        />
      </Spin>
    </Drawer>
  );
};

export default WhitelistDetailDrawer;
