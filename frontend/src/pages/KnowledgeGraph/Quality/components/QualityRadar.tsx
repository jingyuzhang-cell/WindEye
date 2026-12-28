import ReactECharts from 'echarts-for-react';
import React, { useMemo } from 'react';

import type { QualityDimension } from '@/api/knowledgeGraph';

interface QualityRadarProps {
  dimensions: QualityDimension[];
  scoreColors: Record<string, string>;
}

/**
 * Radar chart visualizing the four quality dimension scores (0-100).
 */
const QualityRadar: React.FC<QualityRadarProps> = ({
  dimensions,
  scoreColors,
}) => {
  const option = useMemo(() => {
    const dims = dimensions.filter(
      (d) => ['completeness', 'consistency', 'accuracy', 'timeliness'].includes(d.code),
    );
    return {
      tooltip: {
        trigger: 'item',
        formatter: (params: any) => {
          const dim = dims.find((d) => d.name === params.name);
          return `${params.name}<br/>得分：<b>${params.value}</b> / 100${
            dim ? `<br/>权重：${dim.weight_percent}%` : ''
          }`;
        },
      },
      radar: {
        center: ['50%', '52%'],
        radius: '65%',
        indicator: dims.map((d) => ({
          name: `${d.name}\n(${d.weight_percent}%)`,
          max: 100,
        })),
        axisName: {
          color: '#595959',
          fontSize: 12,
        },
        splitArea: {
          areaStyle: {
            color: ['rgba(22,119,255,0.03)', 'rgba(22,119,255,0.07)'],
          },
        },
        splitLine: { lineStyle: { color: '#e8e8e8' } },
        axisLine: { lineStyle: { color: '#d9d9d9' } },
      },
      series: [
        {
          type: 'radar',
          symbol: 'circle',
          symbolSize: 6,
          data: [
            {
              value: dims.map((d) => d.score),
              name: '当前评分',
              lineStyle: { color: '#1677ff', width: 2 },
              itemStyle: { color: '#1677ff' },
              areaStyle: { color: 'rgba(22,119,255,0.18)' },
            },
          ],
        },
      ],
    };
  }, [dimensions, scoreColors]);

  return <ReactECharts option={option} style={{ height: 300 }} notMerge />;
};

export default QualityRadar;
