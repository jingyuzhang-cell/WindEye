import { Progress, Table, Tag, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import React, { useMemo } from 'react';

import type {
  QualityDimension,
  QualityIndicator,
} from '@/api/knowledgeGraph';

const { Text } = Typography;

interface IndicatorSystemProps {
  dimensions: QualityDimension[];
}

type IndicatorRow = QualityIndicator & {
  dimension_code: string;
  dimension_name: string;
  key: string;
};

const DIMENSION_COLORS: Record<string, string> = {
  completeness: 'blue',
  consistency: 'purple',
  accuracy: 'cyan',
  timeliness: 'orange',
};

/**
 * Full indicator-system table grouped by the four quality dimensions:
 * indicator definition, formula, current value, score and weight.
 */
const IndicatorSystem: React.FC<IndicatorSystemProps> = ({ dimensions }) => {
  const rows = useMemo<IndicatorRow[]>(
    () =>
      dimensions.flatMap((dim) =>
        dim.indicators.map((ind) => ({
          ...ind,
          key: `${dim.code}-${ind.code}`,
          dimension_code: dim.code,
          dimension_name: dim.name,
        })),
      ),
    [dimensions],
  );

  const columns = useMemo<ColumnsType<IndicatorRow>>(
    () => [
      {
        title: '维度',
        dataIndex: 'dimension_name',
        width: 90,
        render: (_, record) => (
          <Tag color={DIMENSION_COLORS[record.dimension_code]}>
            {record.dimension_name}
          </Tag>
        ),
      },
      {
        title: '指标名称',
        dataIndex: 'name',
        width: 170,
        render: (value: string) => <Text strong>{value}</Text>,
      },
      {
        title: '指标定义',
        dataIndex: 'definition',
      },
      {
        title: '计算口径',
        dataIndex: 'formula',
        width: 220,
        render: (value: string) => (
          <Text code style={{ fontSize: 12 }}>
            {value}
          </Text>
        ),
      },
      {
        title: '当前值',
        dataIndex: 'value',
        width: 110,
        render: (value: string) => <Text>{value}</Text>,
      },
      {
        title: '得分',
        dataIndex: 'score',
        width: 130,
        sorter: (a, b) => a.score - b.score,
        render: (score: number) => (
          <Progress
            percent={score}
            size="small"
            strokeColor={
              score >= 80 ? '#52c41a' : score >= 60 ? '#1677ff' : '#f5222d'
            }
            format={(p) => `${p} 分`}
          />
        ),
      },
      {
        title: '权重',
        dataIndex: 'weight',
        width: 90,
        sorter: (a, b) => a.weight - b.weight,
        render: (weight: number) => `${Math.round(weight * 100)}%`,
      },
    ],
    [],
  );

  return (
    <div>
      <div style={{ marginBottom: 16, display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        {dimensions.map((dim) => (
          <Tag
            key={dim.code}
            color={DIMENSION_COLORS[dim.code]}
            style={{ padding: '2px 10px' }}
          >
            {dim.name}：{dim.score} 分（权重 {dim.weight_percent}%）
          </Tag>
        ))}
      </div>
      <Table<IndicatorRow>
        columns={columns}
        dataSource={rows}
        size="middle"
        pagination={false}
        scroll={{ x: 1100 }}
      />
    </div>
  );
};

export default IndicatorSystem;
