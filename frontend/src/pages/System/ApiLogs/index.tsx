import { PageContainer, type ProColumns, ProTable } from '@ant-design/pro-components';
import { Button, Card, Col, DatePicker, Descriptions, Drawer, Row, Space, Statistic, Table, Tag, Typography } from 'antd';
import React, { useEffect, useMemo, useState } from 'react';
import ReactECharts from 'echarts-for-react';
import dayjs from 'dayjs';
import { systemApi } from '@/services/system';

const { Paragraph, Text } = Typography;

type OpenApiStats = {
  apiSource: string;
  updatedAt: string;
  periods: Record<string, {
    total: number;
    success: number;
    errors: number;
    successRate: number;
    averageLatencyMs: number;
  }>;
  endpoints: Array<{
    key: string;
    name: string;
    method: string;
    path: string;
    today: number;
    week: number;
    month: number;
    total: number;
    errors: number;
    successRate: number;
    averageLatencyMs: number;
  }>;
  daily: Array<{
    date: string;
    count: number;
    errors: number;
    successRate: number;
  }>;
  weekly: Array<{
    week: string;
    count: number;
    errors: number;
    successRate: number;
  }>;
  monthly: Array<{
    month: string;
    count: number;
    errors: number;
    successRate: number;
  }>;
};

type ApiLogsProps = {
  embedded?: boolean;
};

export default function ApiLogs({ embedded = false }: ApiLogsProps) {
  const [stats, setStats] = useState<OpenApiStats>();
  const [detailOpen, setDetailOpen] = useState(false);
  const [detail, setDetail] = useState<any>();
  const [dateRange, setDateRange] = useState<[dayjs.Dayjs | null, dayjs.Dayjs | null]>([
    dayjs().subtract(30, 'day'),
    dayjs(),
  ]);

  useEffect(() => {
    void systemApi.openApiStats().then((res) => setStats(res.data));
  }, []);

  // 根据日期范围过滤每日数据
  const filteredDailyData = useMemo(() => {
    const rawData = stats?.daily ?? [];
    if (!dateRange[0] || !dateRange[1]) return rawData;

    const start = dateRange[0];
    const end = dateRange[1];

    return rawData.filter((item) => {
      const d = dayjs(item.date);
      return d.isAfter(start.subtract(1, 'day')) && d.isBefore(end.add(1, 'day'));
    });
  }, [stats, dateRange]);

  // 折线图配置
  const trendChartOption = useMemo(() => {
    const sorted = [...filteredDailyData].sort(
      (a, b) => dayjs(a.date).valueOf() - dayjs(b.date).valueOf(),
    );
    const dates = sorted.map((d) => d.date);
    const counts = sorted.map((d) => d.count);
    const errors = sorted.map((d) => d.errors);

    return {
      tooltip: {
        trigger: 'axis' as const,
        formatter: (params: any) => {
          const items = Array.isArray(params) ? params : [params];
          let html = `<strong>${items[0]?.axisValue || ''}</strong><br/>`;
          for (const p of items) {
            if (p.value !== null && p.value !== undefined) {
              html += `${p.marker} ${p.seriesName}: ${p.value}<br/>`;
            }
          }
          return html;
        },
      },
      legend: { data: ['调用次数', '错误数'], bottom: 0, textStyle: { fontSize: 10 } },
      grid: { left: 40, right: 16, top: 12, bottom: 30, containLabel: true },
      xAxis: {
        type: 'category' as const,
        data: dates,
        axisLabel: { fontSize: 10, color: '#94a3b8', rotate: dates.length > 15 ? 30 : 0 },
        axisLine: { lineStyle: { color: '#e2e8f0' } },
        axisTick: { show: false },
      },
      yAxis: {
        type: 'value' as const,
        minInterval: 1,
        axisLabel: { fontSize: 10, color: '#94a3b8' },
        splitLine: { lineStyle: { color: '#f1f5f9' } },
      },
      series: [
        {
          name: '调用次数',
          type: 'line' as const,
          smooth: true,
          symbol: 'circle',
          symbolSize: 4,
          lineStyle: { width: 2, color: '#2855D1' },
          itemStyle: { color: '#2855D1' },
          areaStyle: {
            color: {
              type: 'linear' as const,
              x: 0, y: 0, x2: 0, y2: 1,
              colorStops: [
                { offset: 0, color: 'rgba(40, 85, 209, 0.15)' },
                { offset: 1, color: 'rgba(40, 85, 209, 0.01)' },
              ],
            },
          },
          data: counts,
        },
        {
          name: '错误数',
          type: 'line' as const,
          smooth: true,
          symbol: 'circle',
          symbolSize: 4,
          lineStyle: { width: 2, color: '#E53E3E', type: 'dashed' as const },
          itemStyle: { color: '#E53E3E' },
          data: errors,
        },
      ],
    };
  }, [filteredDailyData]);

  const columns: ProColumns<any>[] = [
    { title: '时间', dataIndex: 'createdAt', valueType: 'dateTime', search: false },
    { title: '接口名称', dataIndex: 'apiName', search: false, ellipsis: true },
    {
      title: '方法',
      dataIndex: 'method',
      valueType: 'select',
      valueEnum: {
        GET: { text: 'GET' },
        POST: { text: 'POST' },
        PUT: { text: 'PUT' },
        PATCH: { text: 'PATCH' },
        DELETE: { text: 'DELETE' },
      },
      fieldProps: {
        placeholder: '请选择方法',
        allowClear: true,
      },
      width: 90,
    },
    {
      title: '路径',
      dataIndex: 'path',
      valueType: 'select',
      valueEnum: {
        '/api/v1/graph/search-all': { text: '跨层关键词搜索' },
        '/api/v1/graph/expand/': { text: 'N跳展开子图' },
        '/api/v1/governance/community-discovery': { text: '风险主体群体发现' },
        '/api/v1/governance/risk-paths': { text: '风险传导路径分析' },
        '/api/v1/governance/compliance-report': { text: '协同治理社区报告' },
      },
      fieldProps: {
        placeholder: '请选择接口',
        allowClear: true,
      },
      ellipsis: true,
    },
    {
      title: '状态',
      dataIndex: 'statusCode',
      valueType: 'digit',
      search: false,
      render: (_, row) => <Tag color={row.statusCode < 400 ? 'success' : 'error'}>{row.statusCode}</Tag>,
      width: 90,
    },
    {
      title: '结果',
      dataIndex: 'success',
      valueType: 'select',
      valueEnum: {
        true: { text: '成功', status: 'Success' },
        false: { text: '失败', status: 'Error' },
      },
      render: (_, row) => <Tag color={row.success ? 'success' : 'error'}>{row.success ? '成功' : '失败'}</Tag>,
      width: 90,
    },
    { title: '耗时(ms)', dataIndex: 'latencyMs', sorter: true, search: false },
    { title: '调用时间', dataIndex: 'createdAtRange', hideInTable: true, valueType: 'dateTimeRange' },
    { title: '请求用户', dataIndex: 'username', hideInTable: true },
    { title: 'Trace ID', dataIndex: 'traceId', copyable: true, search: false },
    { title: 'Trace ID', dataIndex: 'traceId', hideInTable: true, search: false },
    {
      title: '操作',
      valueType: 'option',
      render: (_, row) => [
        <Button
          key="detail"
          type="link"
          onClick={async () => {
            const res = await systemApi.openApiCallLogDetail(row.id);
            setDetail(res.data);
            setDetailOpen(true);
          }}
        >
          查看详情
        </Button>,
      ],
    },
  ];

  const endpointColumns = [
    { title: '开放接口', dataIndex: 'name' },
    {
      title: '方法',
      dataIndex: 'method',
      width: 90,
      render: (method: string) => <Tag color="blue">{method}</Tag>,
    },
    { title: '路径', dataIndex: 'path', ellipsis: true },
    { title: '今日', dataIndex: 'today', width: 90 },
    { title: '本周', dataIndex: 'week', width: 90 },
    { title: '本月', dataIndex: 'month', width: 90 },
    { title: '累计', dataIndex: 'total', width: 90 },
    { title: '错误数', dataIndex: 'errors', width: 90 },
    {
      title: '成功率',
      dataIndex: 'successRate',
      width: 100,
      render: (value: number) => `${value}%`,
    },
    { title: '平均耗时(ms)', dataIndex: 'averageLatencyMs', width: 120 },
  ];

  const content = (
    <>
      <Card
        title="监控总览"
        style={{ marginBottom: 16 }}
        extra={<Text type="secondary">来源：{stats?.apiSource ?? 'docs/开放API接口文档.docx'}</Text>}
      >
        <Row gutter={[16, 16]}>
          <Col xs={24} sm={12} lg={6}>
            <Statistic title="今日调用" value={stats?.periods.today.total ?? 0} />
          </Col>
          <Col xs={24} sm={12} lg={6}>
            <Statistic title="本周调用" value={stats?.periods.week.total ?? 0} />
          </Col>
          <Col xs={24} sm={12} lg={6}>
            <Statistic title="本月调用" value={stats?.periods.month.total ?? 0} />
          </Col>
          <Col xs={24} sm={12} lg={6}>
            <Statistic title="累计调用" value={stats?.periods.total.total ?? 0} />
          </Col>
          <Col xs={24} sm={12} lg={6}>
            <Statistic
              title="今日成功率"
              suffix="%"
              precision={1}
              value={stats?.periods.today.successRate ?? 100}
            />
          </Col>
          <Col xs={24} sm={12} lg={6}>
            <Statistic title="今日错误数" value={stats?.periods.today.errors ?? 0} />
          </Col>
          <Col xs={24} sm={12} lg={6}>
            <Statistic title="近 7 天调用" value={stats?.periods.last7Days.total ?? 0} />
          </Col>
          <Col xs={24} sm={12} lg={6}>
            <Statistic
              title="平均耗时(ms)"
              precision={1}
              value={stats?.periods.last30Days.averageLatencyMs ?? 0}
            />
          </Col>
        </Row>
      </Card>

      <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
        <Col span={24}>
          <Card title="开放接口调用排行">
            <Table
              size="small"
              rowKey="key"
              columns={endpointColumns}
              dataSource={stats?.endpoints ?? []}
              pagination={{ defaultPageSize: 10, pageSizeOptions: [10, 20, 50], showSizeChanger: true, size: 'small' }}
              scroll={{ x: 'max-content' }}
            />
          </Card>
        </Col>
      </Row>
      <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
        <Col span={24}>
          <Card
            title="调用趋势"
            size="small"
            extra={
              <DatePicker.RangePicker
                size="small"
                value={dateRange}
                onChange={(dates) => {
                  if (dates && dates[0] && dates[1]) {
                    setDateRange(dates as [dayjs.Dayjs, dayjs.Dayjs]);
                  }
                }}
                allowClear={false}
                style={{ width: 260 }}
              />
            }
          >
            <ReactECharts
              option={trendChartOption}
              style={{ height: 280 }}
            />
          </Card>
        </Col>
      </Row>

      <ProTable
        rowKey="id"
        headerTitle="开放 API 调用明细"
        columns={columns}
        options={false}
        request={async (params) => {
          const [startTime, endTime] = Array.isArray(params.createdAtRange)
            ? params.createdAtRange
            : [];
          const res = await systemApi.openApiCallLogs({
            page: params.current,
            pageSize: params.pageSize,
            method: params.method,
            path: params.path,
            statusCode: params.statusCode,
            success: params.success,
            minLatencyMs: params.minLatencyMs,
            maxLatencyMs: params.maxLatencyMs,
            startTime,
            endTime,
            traceId: params.traceId,
            username: params.username,
          });
          return { data: res.data, total: res.total, success: res.success };
        }}
      />
      <Drawer
        title="开放 API 调用详情"
        width={720}
        open={detailOpen}
        onClose={() => setDetailOpen(false)}
      >
        <Descriptions column={1} bordered size="small">
          <Descriptions.Item label="接口名称">{detail?.apiName ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="Trace ID">{detail?.traceId ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="请求方法">{detail?.method ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="请求路径">{detail?.path ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="请求用户">{detail?.username ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="IP">{detail?.ipAddress ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="状态码">{detail?.statusCode ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="结果">
            <Tag color={detail?.success ? 'success' : 'error'}>{detail?.success ? '成功' : '失败'}</Tag>
          </Descriptions.Item>
          <Descriptions.Item label="耗时">{detail?.latencyMs ?? 0} ms</Descriptions.Item>
          <Descriptions.Item label="调用时间">{detail?.createdAt ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="错误信息">{detail?.errorMessage ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="User-Agent">{detail?.userAgent ?? '-'}</Descriptions.Item>
        </Descriptions>
        <Space direction="vertical" style={{ width: '100%', marginTop: 16 }} size={16}>
          <Card size="small" title="请求摘要">
            {detail?.requestSummary ? (
              <pre style={{ maxHeight: 300, overflow: 'auto', fontSize: 12, background: '#f8fafc', padding: 12, borderRadius: 6 }}>
                {JSON.stringify(detail.requestSummary, null, 2)}
              </pre>
            ) : (
              <Text type="secondary">无请求摘要数据</Text>
            )}
          </Card>
          <Card size="small" title="响应摘要">
            {detail?.responseSummary ? (
              <pre style={{ maxHeight: 400, overflow: 'auto', fontSize: 12, background: '#f8fafc', padding: 12, borderRadius: 6 }}>
                {JSON.stringify(detail.responseSummary, null, 2)}
              </pre>
            ) : (
              <Text type="secondary">无响应摘要数据</Text>
            )}
          </Card>
        </Space>
      </Drawer>
    </>
  );

  if (embedded) {
    return content;
  }

  return (
    <PageContainer
      title="开放 API 调用监控"
      content="合并展示开放 API 总览、接口排行、周期趋势和调用明细。统计范围来自开放 API 接口文档。"
    >
      {content}
    </PageContainer>
  );
}
