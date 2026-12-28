import React from 'react'
import { NODE_TYPE_COLORS, NODE_TYPE_LABELS, RELATION_LABELS, EDGE_COLORS } from './graphStyles'

export interface LegendStats {
  totalNodes: number
  totalEdges: number
  nodeCounts: Record<string, number>
  edgeCounts: Record<string, number>
  riskLevelCounts?: Record<string, number>
}

export interface LegendPanelProps {
  stats: LegendStats | null
  /** 完整证据子图统计（类型 chips 使用），为空时回退到可见统计 */
  fullStats?: LegendStats | null
  /** 已加载图中的节点/边总数（非当前可见），用于「已加载 / 可见」区分 */
  loadedNodes: number
  loadedEdges: number
  /** 当前筛选中的节点类型（[] = 全部）。与 GraphFilterBar 共享同一份状态。 */
  selectedNodeTypes: string[]
  selectedRelationTypes: string[]
  onToggleNodeType: (type: string) => void
  onToggleRelationType: (rel: string) => void
  onHighlight: (category: string | null) => void
  /** 可见结果是否因性能上限被截断 */
  truncated?: boolean
}

const fmt = (n: number) => (n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n))

const LegendPanel: React.FC<LegendPanelProps> = ({
  stats,
  fullStats,
  loadedNodes,
  loadedEdges,
  selectedNodeTypes,
  selectedRelationTypes,
  onToggleNodeType,
  onToggleRelationType,
  onHighlight,
  truncated,
}) => {
  const isNodeHidden = (type: string) =>
    selectedNodeTypes.length > 0 && !selectedNodeTypes.includes(type)
  const isEdgeHidden = (rel: string) =>
    selectedRelationTypes.length > 0 && !selectedRelationTypes.includes(rel)

  if (!stats || stats.totalNodes === 0) return null

  // 类型/关系 chips 展示完整证据子图统计；无 fullStats 时回退可见统计
  const chipStats = fullStats && fullStats.totalNodes > 0 ? fullStats : stats

  const nodeCountTotal = stats.totalNodes || 0
  const edgeCountTotal =
    stats.totalEdges || Object.values(stats.edgeCounts).reduce((a, b) => a + b, 0)

  return (
    <div style={styles.root}>
      <div style={styles.row}>
        <div style={styles.labelGroup}>
          <span style={styles.rowLabel}>实体</span>
          <span style={styles.rowTotal}>可见 {fmt(nodeCountTotal)} / 已加载 {fmt(loadedNodes)}</span>
        </div>
        <div style={styles.divider} />
        <div style={styles.chips}>
          {Object.keys(NODE_TYPE_LABELS).map((type) => {
            const count = chipStats.nodeCounts[type] ?? 0
            if (count === 0) return null
            const color = NODE_TYPE_COLORS[type] || '#8c8c8c'
            const hidden = isNodeHidden(type)
            return (
              <div
                key={type}
                title={fullStats ? `完整证据子图数量：${fmt(count)}` : undefined}
                onMouseEnter={() => onHighlight(type)}
                onMouseLeave={() => onHighlight(null)}
                onClick={() => onToggleNodeType(type)}
                style={{
                  ...styles.nodeChip,
                  background: hidden ? `${color}08` : `${color}12`,
                  border: `1px solid ${hidden ? `${color}15` : `${color}30`}`,
                  color: hidden ? `${color}60` : color,
                }}
              >
                <span
                  style={{ ...styles.chipDot, background: color, opacity: hidden ? 0.3 : 1 }}
                />
                <span style={styles.chipText}>
                  {NODE_TYPE_LABELS[type]} {fmt(count)}
                </span>
              </div>
            )
          })}
        </div>
      </div>

      <div style={{ height: 1, background: '#e2e8f0', margin: '10px 0' }} />

      {edgeCountTotal > 0 && (
        <div style={{ ...styles.row, marginTop: 12 }}>
          <div style={styles.labelGroup}>
            <span style={styles.rowLabel}>关系</span>
            <span style={styles.rowTotal}>可见 {fmt(edgeCountTotal)} / 已加载 {fmt(loadedEdges)}</span>
          </div>
          <div style={styles.divider} />
          <div style={styles.chips}>
            {Object.entries(chipStats.edgeCounts).map(([rel, count]) => {
              if (count === 0 || rel === 'UNKNOWN') return null
              const label = RELATION_LABELS[rel] || rel
              const color = EDGE_COLORS[rel] || '#8c8c8c'
              const hidden = isEdgeHidden(rel)
              return (
                <div
                  key={rel}
                  title={fullStats ? `完整证据子图数量：${fmt(count)}` : undefined}
                  onMouseEnter={() => onHighlight(rel)}
                  onMouseLeave={() => onHighlight(null)}
                  onClick={() => onToggleRelationType(rel)}
                  style={{
                    ...styles.edgeChip,
                    background: hidden ? `${color}08` : `${color}12`,
                    borderColor: hidden ? `${color}15` : `${color}30`,
                    color: hidden ? `${color}60` : color,
                  }}
                >
                  <span
                    style={{ ...styles.chipDot, background: color, opacity: hidden ? 0.3 : 1 }}
                  />
                  <span style={styles.chipText}>
                    {label} {fmt(count)}
                  </span>
                </div>
              )
            })}
          </div>
        </div>
      )}

      {truncated && (
        <div style={styles.truncateHint}>
          可见节点/边超出上限，已按优先级截断，仅展示部分
        </div>
      )}

      <style>{`
        .legend-scroll::-webkit-scrollbar { display: none; }
        .legend-scroll { scrollbar-width: none; }
      `}</style>
    </div>
  )
}

const styles: Record<string, React.CSSProperties> = {
  root: {
    display: 'flex',
    flexDirection: 'column',
    padding: '10px 16px',
    background: '#ffffff',
    borderBottom: '1px solid #f1f5f9',
    flexShrink: 0,
    width: '100%',
  },
  row: {
    display: 'flex',
    alignItems: 'center',
    width: '100%',
  },
  labelGroup: {
    display: 'flex',
    alignItems: 'baseline',
    gap: 4,
    minWidth: 150,
    flexShrink: 0,
  },
  rowLabel: {
    fontSize: 13,
    fontWeight: 700,
    color: '#1e293b',
  },
  rowTotal: {
    fontSize: 11,
    fontWeight: 500,
    color: '#94a3b8',
  },
  divider: {
    width: 1,
    height: 14,
    background: '#e2e8f0',
    margin: '0 12px',
    flexShrink: 0,
  },
  chips: {
    display: 'flex',
    alignItems: 'center',
    gap: 6,
    flexWrap: 'wrap',
    flex: 1,
    paddingBottom: 2,
  },
  nodeChip: {
    display: 'flex',
    alignItems: 'center',
    gap: 5,
    padding: '2px 8px',
    borderRadius: 6,
    transition: 'all 0.15s ease',
    whiteSpace: 'nowrap',
    cursor: 'pointer',
    userSelect: 'none',
  },
  edgeChip: {
    display: 'flex',
    alignItems: 'center',
    gap: 5,
    padding: '2px 8px',
    borderRadius: 6,
    border: '1px solid',
    transition: 'all 0.15s ease',
    whiteSpace: 'nowrap',
    cursor: 'pointer',
    userSelect: 'none',
  },
  chipDot: {
    width: 5,
    height: 5,
    borderRadius: '50%',
  },
  chipText: {
    fontSize: 12,
    fontWeight: 600,
  },
  truncateHint: {
    fontSize: 11,
    color: '#d46b08',
    fontWeight: 600,
    marginTop: 6,
  },
}

export default LegendPanel
