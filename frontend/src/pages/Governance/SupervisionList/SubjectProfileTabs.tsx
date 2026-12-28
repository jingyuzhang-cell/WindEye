import { Descriptions, Empty, Table, Tabs, Tag, Typography } from 'antd';
import type { TabsProps } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import React, { useEffect, useState } from 'react';
import {
  type WhitelistBasicInfo,
  type WhitelistListingInfo,
  type WhitelistShareholderItem,
} from '@/api/governanceList';

const { Text } = Typography;

/** 主体三表详情载荷（黑名单 / 白名单 / 样本库共用） */
export interface SubjectProfileDetail {
  basic?: WhitelistBasicInfo | null;
  listings?: WhitelistListingInfo[];
  listings_total?: number;
  shareholders?: {
    total: number;
    page: number;
    pageSize: number;
    items: WhitelistShareholderItem[];
  };
}

interface SubjectProfileTabsProps {
  detail: SubjectProfileDetail | null;
  /** 额外前置 Tab（如黑名单「分析属性」、样本库「抽样信息」） */
  leadingTabs?: TabsProps['items'];
  /** 当前激活 Tab（受控时配合 onActiveKeyChange） */
  activeKey?: string;
  onActiveKeyChange?: (key: string) => void;
  /** 股东翻页（服务端分页） */
  onFetchShareholders: (page: number, pageSize: number) => Promise<void>;
  /** 上市信息为空时的提示文案 */
  listingEmptyText?: string;
}

/** 工商基础信息字段（extra_json 兜底字段自动追加） */
const BASIC_FIELDS: { key: string; label: string }[] = [
  { key: 'subject_name', label: '企业名称' },
  { key: 'short_name', label: '企业简称' },
  { key: 'inner_code', label: '企业内码' },
  { key: 'csrc_code', label: '中证企业号' },
  { key: 'credit_code', label: '统一社会信用代码' },
  { key: 'legal_person', label: '法定代表人' },
  { key: 'reg_capital', label: '注册资本' },
  { key: 'establish_date', label: '成立日期' },
  { key: 'company_status', label: '公司状态' },
];

const HOLDER_TYPE_COLORS: Record<string, string> = {
  个人: 'blue',
  机构: 'purple',
  基金: 'cyan',
  其他: 'default',
};

const listingColumns: ColumnsType<WhitelistListingInfo> = [
  { title: '证券代码', dataIndex: 'stock_code', width: 110, render: (v) => v || '-' },
  { title: '证券简称', dataIndex: 'stock_short_name', width: 130, render: (v) => v || '-' },
  { title: '证券全称', dataIndex: 'subject_name', ellipsis: true },
  { title: '交易市场', dataIndex: 'exchange', width: 120, render: (v) => v || '-' },
  {
    title: '上市状态',
    dataIndex: 'list_status',
    width: 110,
    render: (v: string | null, row) =>
      v ? (
        <Tag color={v.includes('正常') ? 'green' : 'default'} title={`源状态码：${row.list_status_raw ?? '-'}`}>
          {v}
        </Tag>
      ) : (
        '-'
      ),
  },
  { title: '上市日期', dataIndex: 'list_date', width: 120, render: (v) => v || '-' },
];

const shareholderColumns: ColumnsType<WhitelistShareholderItem> = [
  { title: '股东名称', dataIndex: 'holder_name', ellipsis: true, render: (v) => v || '-' },
  {
    title: '股东类型',
    dataIndex: 'holder_type',
    width: 110,
    render: (v: string | null, row) =>
      v ? (
        <Tag color={HOLDER_TYPE_COLORS[v] ?? 'default'} title={`源类型码：${row.holder_type_raw ?? '-'}`}>
          {v}
        </Tag>
      ) : (
        '-'
      ),
  },
  { title: '报告时间', dataIndex: 'report_date', width: 120, render: (v) => v || '-' },
  { title: '认缴出资比例', dataIndex: 'subscribe_ratio', width: 130, render: (v) => v || '-' },
  { title: '认缴金额(万元)', dataIndex: 'subscribe_amount', width: 140, render: (v) => v || '-' },
  { title: '实缴金额(万元)', dataIndex: 'paid_amount', width: 140, render: (v) => v || '-' },
];

/**
 * 主体三表信息 Tabs（工商基础 / 上市信息 / 股东信息）。
 *
 * 黑名单、白名单、当前抽样样本库三处详情抽屉共用，保证展示口径一致；
 * 股东翻页由调用方实现（服务端分页）。
 */
const SubjectProfileTabs: React.FC<SubjectProfileTabsProps> = ({
  detail,
  leadingTabs,
  activeKey,
  onActiveKeyChange,
  onFetchShareholders,
  listingEmptyText = '该主体暂无上市信息',
}) => {
  const basic = detail?.basic ?? null;
  const listings = detail?.listings ?? [];
  const listingsTotal = detail?.listings_total ?? listings.length;

  const [innerKey, setInnerKey] = useState<string>('basic');
  const [shLoading, setShLoading] = useState(false);
  const [shItems, setShItems] = useState<WhitelistShareholderItem[]>([]);
  const [shTotal, setShTotal] = useState(0);
  const [shPage, setShPage] = useState(1);
  const [shPageSize, setShPageSize] = useState(20);
  // 已聚焦过的主体标识：仅在「切换主体」时才自动聚焦，避免股东翻页等
  // 载荷刷新把页签重置回第一个 Tab
  const focusedSubjectRef = React.useRef<string | null>(null);

  // 载荷变化时同步股东分页状态；首次加载某个主体时聚焦到第一个有数据的 Tab
  useEffect(() => {
    setShItems(detail?.shareholders?.items ?? []);
    setShTotal(detail?.shareholders?.total ?? 0);
    setShPage(detail?.shareholders?.page ?? 1);
    setShPageSize(detail?.shareholders?.pageSize ?? 20);

    const subjectKey = basic?.subject_name ?? listings[0]?.company_name ?? null;
    if (activeKey !== undefined) return; // 受控模式由调用方决定
    if (subjectKey && focusedSubjectRef.current !== subjectKey) {
      focusedSubjectRef.current = subjectKey;
      if (basic) setInnerKey('basic');
      else if (listings.length) setInnerKey('listing');
      else if ((detail?.shareholders?.total ?? 0) > 0) setInnerKey('shareholder');
    }
  }, [detail, basic, listings, activeKey]);

  const basicItems = React.useMemo(() => {
    if (!basic) return [] as { key: string; label: string; children: React.ReactNode }[];
    const items = BASIC_FIELDS.map((f) => ({
      key: f.key,
      label: f.label,
      children: ((basic as any)[f.key] as string) || <Text type="secondary">-</Text>,
    }));
    items.push({
      key: 'main_business',
      label: '主营业务',
      children: basic.main_business || <Text type="secondary">-</Text>,
    });
    if (basic.source_file) {
      items.push({ key: 'source_file', label: '数据来源文件', children: basic.source_file });
    }
    if (basic.imported_at) {
      items.push({ key: 'imported_at', label: '导入时间', children: basic.imported_at });
    }
    Object.entries(basic.extra ?? {}).forEach(([k, v]) => {
      items.push({
        key: `extra-${k}`,
        label: k,
        children: v == null || v === '' ? <Text type="secondary">-</Text> : String(v),
      });
    });
    return items;
  }, [basic]);

  const tabs: TabsProps['items'] = [
    ...(leadingTabs ?? []),
    {
      key: 'basic',
      label: '工商基础信息',
      children: basic ? (
        <Descriptions column={2} size="small" bordered items={basicItems} styles={{ label: { width: 140 } }} />
      ) : (
        <Empty description="该主体暂无工商基础信息（未导入或非上市公司）" />
      ),
    },
    {
      key: 'listing',
      label: `上市信息${listings.length ? `（${listingsTotal}）` : ''}`,
      children: listings.length ? (
        <>
          {listingsTotal > listings.length ? (
            <Text type="secondary" style={{ display: 'block', marginBottom: 8 }}>
              该主体共 {listingsTotal} 只证券，展示前 {listings.length} 只
            </Text>
          ) : null}
          <Table<WhitelistListingInfo>
            rowKey="id"
            size="small"
            columns={listingColumns}
            dataSource={listings}
            pagination={false}
            scroll={{ x: 780, y: 420 }}
          />
        </>
      ) : (
        <Empty description={listingEmptyText} />
      ),
    },
    {
      key: 'shareholder',
      label: `股东信息${shTotal ? `（${shTotal}）` : ''}`,
      children: shTotal ? (
        <Table<WhitelistShareholderItem>
          rowKey="id"
          size="small"
          loading={shLoading}
          columns={shareholderColumns}
          dataSource={shItems}
          scroll={{ x: 900, y: 420 }}
          pagination={{
            current: shPage,
            pageSize: shPageSize,
            total: shTotal,
            showSizeChanger: true,
            showTotal: (t) => `共 ${t} 名股东`,
            onChange: (p, ps) => {
              setShLoading(true);
              void onFetchShareholders(p, ps).finally(() => setShLoading(false));
            },
          }}
        />
      ) : (
        <Empty description="该主体暂无股东信息" />
      ),
    },
  ];

  return (
    <Tabs
      activeKey={activeKey ?? innerKey}
      onChange={(k) => {
        setInnerKey(k);
        onActiveKeyChange?.(k);
      }}
      items={tabs}
    />
  );
};

export default SubjectProfileTabs;
