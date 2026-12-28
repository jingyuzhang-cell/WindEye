import React, { useMemo } from 'react';
import ReactECharts from 'echarts-for-react';

export interface CommunityEdgeData {
  sourceCommunity: number;
  targetCommunity: number;
  relationCount: number;
  riskLevel?: string;
  mainRelations?: string[];
}

interface CommunityHeatmapProps {
  communities: Array<{ communityId: number; size: number }>;
  communityEdges: CommunityEdgeData[];
  height?: number;
}

const RISK_COLORS: Record<string, string> = {
  high: '#f5222d',
  medium: '#faad14',
  low: '#52c41a',
};

const CommunityHeatmap: React.FC<CommunityHeatmapProps> = ({
  communities,
  communityEdges,
  height = 300,
}) => {
  const { ids, labels, maxWeight, matrix } = useMemo(() => {
    const sorted = [...communities].sort((a, b) => b.size - a.size);
    const ids = sorted.map((c) => c.communityId);
    const labels = ids.map((id) => `#${id}`);
    const n = ids.length;
    const idxMap = new Map<number, number>();
    ids.forEach((id, i) => idxMap.set(id, i));

    // Build matrix
    const matrix: number[][] = Array.from({ length: n }, () => Array(n).fill(0));
    let maxWeight = 0;
    for (const edge of communityEdges) {
      const si = idxMap.get(edge.sourceCommunity);
      const ti = idxMap.get(edge.targetCommunity);
      if (si != null && ti != null && si !== ti) {
        matrix[si][ti] = Math.max(matrix[si][ti], edge.relationCount);
        matrix[ti][si] = Math.max(matrix[ti][si], edge.relationCount);
        maxWeight = Math.max(maxWeight, matrix[si][ti]);
      }
    }

    return { ids, labels, maxWeight: Math.max(1, maxWeight), matrix };
  }, [communities, communityEdges]);

  // Build annotations for risk-colored borders on high/mid risk edges
  const visualMapPieces = useMemo(() => {
    const pieces: Array<{
      min?: number;
      max?: number;
      value?: number;
      label: string;
      color: string;
    }> = [];
    const step = Math.max(1, Math.ceil(maxWeight / 8));
    for (let i = 0; i < 8; i++) {
      const vMin = i * step;
      const vMax = i < 7 ? (i + 1) * step - 1 : maxWeight;
      const alpha = 0.12 + (i / 8) * 0.88;
      pieces.push({
        min: vMin,
        max: vMax,
        label: `${vMin}-${vMax}`,
        color: `rgba(37, 99, 235, ${alpha.toFixed(2)})`,
      });
    }
    // Add 0 as grey
    pieces.unshift({
      value: 0,
      label: '0',
      color: '#f8fafc',
    });
    return pieces;
  }, [maxWeight]);

  // Build edge annotations for risk indicators
  const markPoints = useMemo(() => {
    const points: any[] = [];
    for (const edge of communityEdges) {
      const si = ids.indexOf(edge.sourceCommunity);
      const ti = ids.indexOf(edge.targetCommunity);
      if (si === -1 || ti === -1 || si === ti) continue;
      if (edge.riskLevel === 'high' || edge.riskLevel === 'medium') {
        points.push({
          name: `${edge.riskLevel}Risk`,
          coord: [ti, si],
          symbol: 'triangle',
          symbolSize: 8,
          itemStyle: {
            color: RISK_COLORS[edge.riskLevel] || '#faad14',
            borderColor: '#fff',
            borderWidth: 1,
          },
          silent: true,
        });
      }
    }
    return points;
  }, [ids, communityEdges]);

  const option = useMemo(() => {
    if (ids.length === 0) return {};
    return {
      tooltip: {
        position: 'top' as const,
        formatter: (params: any) => {
          const [x, y] = params.data ?? [0, 0];
          const val = matrix[y]?.[x] ?? 0;
          const si = ids[y];
          const ti = ids[x];
          if (si === ti) return `<strong>群体 #${si}</strong><br/>内部关系`;
          // Find the edge for details
          const edge = communityEdges.find(
            (e) =>
              (e.sourceCommunity === si && e.targetCommunity === ti) ||
              (e.sourceCommunity === ti && e.targetCommunity === si),
          );
          const riskTag = edge?.riskLevel
            ? `<br/>风险: <span style="color:${RISK_COLORS[edge.riskLevel] || '#888'}">${edge.riskLevel}</span>`
            : '';
          const rels = edge?.mainRelations?.length
            ? `<br/>关系: ${edge.mainRelations.slice(0, 3).join(', ')}`
            : '';
          return `<strong>群体 #${si} ↔ 群体 #${ti}</strong><br/>关系数: ${val}${riskTag}${rels}`;
        },
      },
      grid: {
        left: 60,
        right: 20,
        top: 12,
        bottom: 32,
      },
      xAxis: {
        type: 'category' as const,
        data: labels,
        position: 'top' as const,
        axisLabel: { fontSize: 10, rotate: ids.length > 8 ? 30 : 0, color: '#64748b' },
        axisTick: { show: false },
        axisLine: { show: false },
        splitArea: { show: false },
      },
      yAxis: {
        type: 'category' as const,
        data: labels,
        axisLabel: { fontSize: 10, color: '#64748b' },
        axisTick: { show: false },
        axisLine: { show: false },
        splitArea: { show: false },
      },
      visualMap: {
        show: false,
        min: 0,
        max: maxWeight,
        pieces: visualMapPieces,
      },
      series: [
        {
          type: 'heatmap',
          data: (() => {
            const data: Array<[number, number, number]> = [];
            for (let i = 0; i < ids.length; i++) {
              for (let j = 0; j < ids.length; j++) {
                const val = matrix[i][j];
                if (val > 0 || i === j) {
                  data.push([j, i, val]);
                }
              }
            }
            return data;
          })(),
          label: {
            show: ids.length <= 10,
            fontSize: 10,
            color: '#475569',
            formatter: (params: any) => {
              const val = params.data?.[2];
              return val && val > 0 ? String(val) : '';
            },
          },
          emphasis: {
            itemStyle: {
              shadowBlur: 8,
              shadowColor: 'rgba(0, 0, 0, 0.3)',
            },
          },
          itemStyle: {
            borderColor: '#fff',
            borderWidth: 1.5,
          },
          markPoint: markPoints.length > 0 ? { data: markPoints } : undefined,
        },
      ],
    };
  }, [ids, labels, matrix, maxWeight, visualMapPieces, communityEdges, markPoints]);

  if (ids.length < 2) {
    return null; // Heatmap needs at least 2 communities to be meaningful
  }

  return (
    <ReactECharts option={option} style={{ height, width: '100%' }} />
  );
};

export default CommunityHeatmap;
