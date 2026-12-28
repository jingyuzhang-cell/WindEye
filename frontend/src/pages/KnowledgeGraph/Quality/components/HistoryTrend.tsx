import { Empty, Table, Tag } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import ReactECharts from 'echarts-for-react';
import dayjs from 'dayjs';
import React, { useMemo } from 'react';

import type { QualityHistory, QualitySnapshot } from '@/api/knowledgeGraph';

interface HistoryTrendProps {
  history: QualityHistory;
}

const DIMENSION_META: { code: string; name: string; color: string }[] = [
  { code: 'completeness', name: '完整性', color: '#1677ff' },
  { code: 'consistency', name: '一致性', color: '#722ed1' },
  { code: 'accuracy', name: '准确性', color: '#13c2c2' },
  { code: 'timeliness', name: '时效性', color: '#fa8c16' },
];

/**
 * Historical quality-score trend — line chart of overall and
 * per-dimension scores across saved snapshots.
 */
const HistoryTrend: React.FC<HistoryTrendProps> = ({ history }) => {
  const items = useMemo(() => [...history.items].reverse(), [history.items]);

  const option = useMemo(() => {
    const labels = items.map((item) => dayjs(item.saved_at).format('MM-DD HH:mm'));
    return {
      tooltip: { trigger: 'axis' },
      legend: { data: ['综合评分', ...DIMENSION_META.map((d) => d.name)] },
      grid: { left: 48, right: 24, top: 48, bottom: 32 },
      xAxis: {
        type: 'category',
        data: labels,
        boundaryGap: false,
      },
      yAxis: {
        type: 'value',
        min: 0,
        max: 100,
        name: '评分',
      },
      series: [
        {
          name: '综合评分',
          type: 'line',
          data: items.map((item) => item.total_score),
          lineStyle: { width: 3 },
          itemStyle: { color: '#cf1322' },
          areaStyle: { color: 'rgba(207,19,34,0.08)' },
        },
        ...DIMENSION_META.map((dim) => ({
          name: dim.name,
          type: 'line' as const,
          data: items.map(
            (item) => item.dimension_scores?.[dim.code] ?? null,
          ),
          lineStyle: { width: 2 },
          itemStyle: { color: dim.color },
        })),
      ],
    };
  }, [items]);

  const columns = useMemo<ColumnsType<QualitySnapshot>>(
    () => [
      {
        title: '保存时间',
        dataIndex: 'saved_at',
        width: 190,
        render: (value: string) => dayjs(value).format('YYYY-MM-DD HH:mm:ss'),
      },
      {
        title: '综合评分',
        dataIndex: 'total_score',
        width: 120,
        sorter: (a, b) => a.total_score - b.total_score,
        render: (value: number) => <strong>{value}</strong>,
      },
      {
        title: '等级',
        dataIndex: 'grade',
        width: 100,
        render: (value: string) => (
          <Tag
            color={
              value === '优秀'
                ? 'green'
                : value === '良好'
                  ? 'blue'
                  : value === '中等'
                    ? 'gold'
                    : value === '及格'
                      ? 'orange'
                      : 'red'
            }
          >
            {value}
          </Tag>
        ),
      },
      ...DIMENSION_META.map((dim) => ({
        title: dim.name,
        width: 100,
        render: (_: unknown, record: QualitySnapshot) => {
          const score = record.dimension_scores?.[dim.code];
          return score != null ? `${score} 分` : '—';
        },
      })),
    ],
    [],
  );

  if (items.length === 0) {
    return (
      <Empty
        style={{ padding: '48px 0' }}
        description="暂无历史评价快照，点击页面右上角「保存快照」后即可在此查看趋势"
      />
    );
  }

  return (
    <div>
      <ReactECharts option={option} style={{ height: 340 }} notMerge />
      <Table<QualitySnapshot>
        columns={columns}
        dataSource={items}
        rowKey="saved_at"
        size="middle"
        pagination={false}
        style={{ marginTop: 16 }}
      />
    </div>
  );
};

export default HistoryTrend;
