import React from 'react'
import { Select, Button } from 'antd'
import { CheckOutlined, ReloadOutlined } from '@ant-design/icons'

export interface FilterOption {
  value: string
  label: string
}

interface GraphFilterBarProps {
  hopDepth: number
  onHopDepthChange: (v: number) => void
  nodeTypes: string[]
  onNodeTypesChange: (v: string[]) => void
  relationTypes: string[]
  onRelationTypesChange: (v: string[]) => void
  nodeTypeOptions: FilterOption[]
  relationTypeOptions: FilterOption[]
  onApply: () => void
  onReset: () => void
  hasPendingChanges: boolean
  hasFilter: boolean
  disabled?: boolean
  /** 附加筛选字段（如群体成员图谱的“核心节点”选择器），渲染在关系类型之后 */
  extraField?: React.ReactNode
}

const HOP_OPTIONS = [1, 2, 3, 4, 5].map((n) => ({ value: n, label: `${n} 跳` }))

const GraphFilterBar: React.FC<GraphFilterBarProps> = ({
  hopDepth,
  onHopDepthChange,
  nodeTypes,
  onNodeTypesChange,
  relationTypes,
  onRelationTypesChange,
  nodeTypeOptions,
  relationTypeOptions,
  onApply,
  onReset,
  hasPendingChanges,
  hasFilter,
  disabled,
  extraField,
}) => {
  return (
    <div style={styles.root}>
      <div style={styles.field}>
        <span style={styles.label}>跳数</span>
        <Select
          size="middle"
          value={hopDepth}
          options={HOP_OPTIONS}
          onChange={onHopDepthChange}
          style={styles.hop}
        />
      </div>

      <div style={styles.field}>
        <span style={styles.label}>节点类型</span>
        <Select
          size="middle"
          mode="multiple"
          allowClear
          maxTagCount={2}
          placeholder="全部"
          value={nodeTypes}
          options={nodeTypeOptions}
          onChange={onNodeTypesChange}
          style={styles.type}
        />
      </div>

      <div style={styles.field}>
        <span style={styles.label}>关系类型</span>
        <Select
          size="middle"
          mode="multiple"
          allowClear
          maxTagCount={2}
          placeholder="全部"
          value={relationTypes}
          options={relationTypeOptions}
          onChange={onRelationTypesChange}
          style={styles.type}
        />
      </div>

      {extraField}

      <Button
        size="middle"
        type="primary"
        icon={<CheckOutlined />}
        onClick={onApply}
        disabled={disabled || !hasPendingChanges}
      >
        确认筛选
      </Button>

      <Button
        size="middle"
        icon={<ReloadOutlined />}
        onClick={onReset}
        disabled={disabled || !hasFilter}
      >
        重置
      </Button>
    </div>
  )
}

const styles: Record<string, React.CSSProperties> = {
  root: {
    display: 'flex',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 10,
    width: '100%',
    padding: '8px 0 2px',
  },
  field: {
    display: 'flex',
    alignItems: 'center',
    gap: 6,
  },
  label: {
    fontSize: 12,
    fontWeight: 600,
    color: '#475569',
    whiteSpace: 'nowrap',
  },
  hop: {
    width: 90,
  },
  type: {
    minWidth: 160,
    maxWidth: 240,
  },
}

export default GraphFilterBar
