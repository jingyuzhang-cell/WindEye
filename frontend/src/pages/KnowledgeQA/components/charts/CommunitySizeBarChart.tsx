import React, { useMemo } from 'react';
import ReactECharts from 'echarts-for-react';
import { COMMUNITY_COLORS } from '../graphStyles';

export interface CommunityBarDatum {
  communityId: number;
  size: number;
  dominantLayer: string;
  labelDistribution: Record<string, number>;
}

interface CommunitySizeBarChartProps {
  communities: CommunityBarDatum[];
  height?: number;
  onCommunityClick?: (communityId: number) => void;
}

const CommunitySizeBarChart: React.FC<CommunitySizeBarChartProps> = ({
  communities,
  height = 300,
  onCommunityClick,
}) => {
  const sorted = useMemo(
    () => [...communities].sort((a, b) => b.size - a.size),
    [communities],
  );

  const option = useMemo(() => {
    if (sorted.length === 0) return {};

    const names = sorted.map((c) => `群体 #${c.communityId}`);
    const sizes = sorted.map((c) => c.size);
    const colors = sorted.map(
      (c) => COMMUNITY_COLORS[c.communityId % COMMUNITY_COLORS.length],
    );

    return {
      tooltip: {
        trigger: 'axis' as const,
        axisPointer: { type: 'shadow' as const },
        formatter: (params: any) => {
          const idx = params[0]?.dataIndex ?? 0;
          const c = sorted[idx];
          if (!c) return '';
          const topLabels = Object.entries(c.labelDistribution || {})
            .sort((a, b) => b[1] - a[1])
            .slice(0, 3)
            .map(([l, n]) => `${l}: ${n}`)
            .join(' | ');
          return [
            `<strong>群体 #${c.communityId}</strong>`,
            `节点: ${c.size}`,
            `主导层: ${c.dominantLayer || '-'}`,
            topLabels ? `标签: ${topLabels}` : '',
          ]
            .filter(Boolean)
            .join('<br/>');
        },
      },
      grid: {
        left: 50,
        right: 20,
        top: 12,
        bottom: 36,
        containLabel: true,
      },
      xAxis: {
        type: 'category' as const,
        data: names,
        axisLabel: {
          rotate: sorted.length > 6 ? 30 : 0,
          fontSize: 10,
          color: '#64748b',
        },
        axisTick: { alignWithLabel: true },
      },
      yAxis: {
        type: 'value' as const,
        name: '节点数',
        nameTextStyle: { fontSize: 10, color: '#94a3b8' },
        axisLabel: { fontSize: 10, color: '#94a3b8' },
        splitLine: { lineStyle: { color: '#f1f5f9' } },
      },
      series: [
        {
          name: '节点数',
          type: 'bar',
          data: sizes.map((val, i) => ({
            value: val,
            itemStyle: {
              color: colors[i],
              borderRadius: [4, 4, 0, 0],
            },
          })),
          barMaxWidth: 48,
          emphasis: {
            itemStyle: { opacity: 0.8 },
          },
        },
      ],
    };
  }, [sorted]);

  const handleClick = (params: any) => {
    if (onCommunityClick && params.dataIndex != null) {
      const c = sorted[params.dataIndex];
      if (c) onCommunityClick(c.communityId);
    }
  };

  if (sorted.length === 0) return null;

  return (
    <ReactECharts
      option={option}
      style={{ height, width: '100%' }}
      onEvents={{ click: handleClick }}
    />
  );
};

export default CommunitySizeBarChart;
