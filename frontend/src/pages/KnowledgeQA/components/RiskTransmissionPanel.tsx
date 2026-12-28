import G6 from '@antv/g6'
import {
  AimOutlined,
  BranchesOutlined,
  NodeIndexOutlined,
  SearchOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons'
import type { ProColumns } from '@ant-design/pro-components'
import { ProTable } from '@ant-design/pro-components'
import {
  Alert,
  Button,
  Card,
  Empty,
  Input,
  Select,
  Slider,
  Space,
  Statistic,
  Tag,
  Tooltip,
  Typography,
} from 'antd'
import React, { useEffect, useMemo, useRef, useState } from 'react'
import type { RiskTransmissionResult, SubgraphNode } from '../types/api'
import { resolveRelationLabel, truncateNodeName } from './graphStyles'

interface Props {
  data: RiskTransmissionResult | null
  isLoading?: boolean
  queryVersion?: number
  seedNames?: string[]
  seedIds?: string[]
  onFetch: (seedNames: string[], seedIds?: string[], maxHop?: number) => void
}

type RiskLevel = 'high' | 'medium' | 'low'

const RISK_COLORS: Record<RiskLevel, string> = {
  high: '#f5222d',
  medium: '#fa8c16',
  low: '#1677ff',
}

const RISK_LABELS: Record<RiskLevel, string> = {
  high: '高风险',
  medium: '中风险',
  low: '低风险',
}

function displayName(node: SubgraphNode | undefined, fallback: string): string {
  if (!node) return fallback
  const props = node.properties || {}
  return String(node.title || node.name || node.label || props.name || props.COMPANY_NM || fallback)
}

function escapeHtml(value: unknown): string {
  return String(value ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;')
}

function normalizedInfluence(path: any): number {
  const value = Number(path?.confidence ?? path?.score ?? 0)
  return value > 1 ? value / 100 : value
}

const RiskTransmissionPanel: React.FC<Props> = ({ data, isLoading, queryVersion, seedNames = [], seedIds = [], onFetch }) => {
  const containerRef = useRef<HTMLDivElement>(null)
  const graphRef = useRef<any>(null)
  const [round, setRound] = useState<number | 'all'>('all')
  const [riskLevel, setRiskLevel] = useState<RiskLevel | 'all'>('all')
  const [minInfluence, setMinInfluence] = useState(0)
  const [selectedPathId, setSelectedPathId] = useState<string | null>(null)
  const [searchText, setSearchText] = useState('')

  const paths = useMemo(() => (data?.paths || []).filter((path: any) => {
    if (round !== 'all' && Number(path.transmission_round || 0) !== round) return false
    if (riskLevel !== 'all' && path.risk_level !== riskLevel) return false
    return normalizedInfluence(path) >= minInfluence
  }), [data?.paths, round, riskLevel, minInfluence])

  const graphData = useMemo(() => {
    const sourceNodes = data?.nodes || []
    const sourceEdges = data?.edges || []
    const nodeById = new Map(sourceNodes.map(node => [String(node.id), node]))
    const edgeById = new Map(sourceEdges.filter(edge => edge.id).map(edge => [String(edge.id), edge]))
    const nodeInfluence = new Map<string, number>()
    const nodeLayer = new Map<string, number>()
    const edgeInfluence = new Map<string, number>()

    paths.forEach((path: any) => {
      const influence = normalizedInfluence(path)
      const nodeIds = Array.isArray(path.node_ids) ? path.node_ids.map(String) : []
      const edgeIds = Array.isArray(path.edge_ids) ? path.edge_ids.map(String) : []
      nodeIds.forEach((id: string, index: number) => {
        nodeInfluence.set(id, Math.max(nodeInfluence.get(id) || 0, influence))
        nodeLayer.set(id, Math.min(nodeLayer.get(id) ?? index, index))
      })
      edgeIds.forEach((id: string) => { edgeInfluence.set(id, Math.max(edgeInfluence.get(id) || 0, influence)) })
    })

    const nodes = Array.from(nodeInfluence.entries()).map(([id, influence]) => {
      const level: RiskLevel = influence > 0.795 ? 'high' : influence >= 0.6 ? 'medium' : 'low'
      const highlighted = selectedPathId && paths.some((path: any) => path.path_id === selectedPathId && (path.node_ids || []).map(String).includes(id))
      const name = displayName(nodeById.get(id), id)
      return {
        id, label: truncateNodeName(name, 20), fullName: name, layer: nodeLayer.get(id) || 0, influence,
        style: { fill: RISK_COLORS[level], stroke: highlighted ? '#722ed1' : '#fff', lineWidth: highlighted ? 5 : 3, shadowColor: RISK_COLORS[level], shadowBlur: level === 'high' ? 12 : 4 },
        labelCfg: { position: 'bottom', offset: 7, style: { fill: '#334155', fontSize: 11 } },
      }
    })

    const edges = Array.from(edgeInfluence.entries()).flatMap(([id, influence]) => {
      const edge = edgeById.get(id); if (!edge) return []
      const level: RiskLevel = influence > 0.795 ? 'high' : influence >= 0.6 ? 'medium' : 'low'
      const highlighted = selectedPathId && paths.some((path: any) => path.path_id === selectedPathId && (path.edge_ids || []).map(String).includes(id))
      const color = highlighted ? '#722ed1' : RISK_COLORS[level]
      const paddingArr = [2, 4, 2, 4] as [number, number, number, number]
      return [{
        id,
        source: String(edge.source),
        target: String(edge.target),
        relation: edge.relation,
        influence,
        label: resolveRelationLabel(edge.relation),
        style: {
          stroke: color,
          lineWidth: highlighted ? 4 : Math.max(1.5, influence * 4),
          opacity: highlighted ? 1 : 0.72,
          endArrow: { path: G6.Arrow.triangle(7, 9, 2), fill: color },
        },
        labelCfg: {
          autoRotate: true,
          style: { fill: '#64748b', fontSize: 10, background: { fill: '#fff', padding: paddingArr } },
        },
      }]
    })
    return { nodes, edges }
  }, [data?.nodes, data?.edges, paths, selectedPathId])

  useEffect(() => {
    if (!containerRef.current || graphData.nodes.length === 0) return undefined
    // 彻底销毁旧图谱并清空容器，防止重影
    if (graphRef.current) {
      graphRef.current.destroy()
      graphRef.current = null
    }
    if (containerRef.current) {
      containerRef.current.innerHTML = ''
    }
    const graph = new G6.Graph({
      container: containerRef.current,
      width: Math.max(720, containerRef.current.clientWidth),
      height: Math.max(400, containerRef.current.clientHeight || 480),
      fitView: true, fitViewPadding: 46,
      layout: { type: 'dagre', rankdir: 'LR', nodesep: 38, ranksep: 105 },
      modes: { default: ['drag-canvas', 'zoom-canvas', 'drag-node'] },
      defaultNode: { type: 'circle', size: 30 },
      defaultEdge: { type: 'cubic-horizontal' },
      plugins: [new G6.Tooltip({
        itemTypes: ['node', 'edge'],
        getContent: (event: any) => {
          const model = event?.item?.getModel?.()
          if (event?.item?.getType?.() === 'edge') return `<div style="padding:8px 10px"><b>${escapeHtml(resolveRelationLabel(model?.relation))}</b><br/>影响值：${Number(model?.influence || 0).toFixed(4)}</div>`
          return `<div style="padding:8px 10px"><b>${escapeHtml(model?.fullName)}</b><br/>最大影响值：${Number(model?.influence || 0).toFixed(4)}</div>`
        },
      })],
    })
    graph.data(graphData)
    graph.render()
    graphRef.current = graph
    return () => {
      if (graphRef.current === graph) {
        graph.destroy()
        graphRef.current = null
      }
    }
  }, [graphData])

  // ── Search trigger ──
  useEffect(() => {
    if (queryVersion === undefined) return
    setRound('all')
    setRiskLevel('all')
    setMinInfluence(0)
    setSelectedPathId(null)
    setSearchText('')
    if (graphRef.current) {
      graphRef.current.fitView(46)
    }
  }, [queryVersion])

  const handleSearch = () => {
    const names = searchText.split(/[,，、\s]+/).map((s) => s.trim()).filter(Boolean)
    if (names.length > 0) onFetch(names, [], 3)
  }

  // ── ProTable columns for key paths ──
  const pathColumns: ProColumns<any>[] = [
    {
      title: '序号', dataIndex: 'index', width: 60, search: false,
      render: (_, __, idx) => idx + 1,
    },
    {
      title: '风险等级', dataIndex: 'risk_level', width: 100,
      valueType: 'select',
      valueEnum: { high: { text: '高风险', status: 'Error' }, medium: { text: '中风险', status: 'Warning' }, low: { text: '低风险', status: 'Processing' } },
      render: (_, row) => <Tag color={row.risk_level === 'high' ? 'red' : row.risk_level === 'medium' ? 'orange' : 'blue'}>{RISK_LABELS[row.risk_level as RiskLevel] || row.risk_level}</Tag>,
    },
    { title: '传播轮次', dataIndex: 'transmission_round', width: 90, search: false },
    {
      title: '影响值', dataIndex: 'confidence', width: 100, search: false, sorter: (a: any, b: any) => normalizedInfluence(a) - normalizedInfluence(b),
      render: (_, row) => normalizedInfluence(row).toFixed(4),
    },
    { title: '路径描述', dataIndex: 'path_text', ellipsis: true, search: false },
    { title: '路径ID', dataIndex: 'path_id', hideInTable: true },
  ]

  const roundOptions = (data?.rounds || []).map(item => ({ value: item.round, label: `第 ${item.round} 轮` }))

  return (
    <div style={{ width: '100%', height: '100%', overflow: 'auto', background: '#f8fafc', display: 'flex', flexDirection: 'column' }}>
      {!data && !isLoading ? (
        <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center', background: '#fff' }}>
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="输入风险主体名称，系统将基于企业关系权重与多前驱影响合成算法展示风险逐轮传播过程"
          />
        </div>
      ) : !data && isLoading ? (
        <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center', background: '#fff' }}>
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="正在识别风险主体；识别完成后将立即启动风险传导算法" />
        </div>
      ) : (
        <div style={{ flex: 1, overflow: 'auto', padding: 16 }}>
          <Space direction="vertical" size={14} style={{ width: '100%' }}>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: 10 }}>
              <Card size="small"><Statistic title="传播路径" value={data?.summary?.pathCount || paths.length} prefix={<BranchesOutlined />} /></Card>
              <Card size="small"><Statistic title="涉及企业" value={data?.nodes?.length || 0} prefix={<NodeIndexOutlined />} /></Card>
              <Card size="small"><Statistic title="传播关系" value={data?.edges?.length || 0} /></Card>
              <Card size="small"><Statistic title="触发风险主体" value={data?.summary?.activatedEntityCount || 0} prefix={<ThunderboltOutlined />} /></Card>
            </div>

            <Card size="small">
              <Space wrap size={18}>
                <Space><span>传播轮次</span><Select value={round} style={{ width: 120 }} options={[{ value: 'all', label: '全部轮次' }, ...roundOptions]} onChange={setRound} /></Space>
                <Space><span>风险等级</span><Select value={riskLevel} style={{ width: 120 }} options={[{ value: 'all', label: '全部等级' }, { value: 'high', label: '高风险' }, { value: 'medium', label: '中风险' }, { value: 'low', label: '低风险' }]} onChange={setRiskLevel} /></Space>
                <Space style={{ minWidth: 260 }}><span>影响值 ≥</span><Slider min={0} max={1} step={0.05} value={minInfluence} onChange={setMinInfluence} style={{ width: 150 }} /><Tag color="blue">{minInfluence.toFixed(2)}</Tag></Space>
                <Tooltip title="重置图谱视图"><Button icon={<AimOutlined />} onClick={() => graphRef.current?.fitView?.(46)} /></Tooltip>
              </Space>
            </Card>

            <Card title={`分层传导图（${graphData.nodes.length} 个节点 / ${graphData.edges.length} 条边）`} styles={{ body: { padding: 0 } }}>
              {graphData.nodes.length ? (
                <div ref={containerRef} style={{ width: '100%', height: '100%', minHeight: 750, background: '#fff' }} />
              ) : (
                <div style={{ height: 360, display: 'flex', alignItems: 'center', justifyContent: 'center' }}><Empty description="当前筛选条件下没有风险传导路径" /></div>
              )}
            </Card>

            {/* Paginated key paths table */}
            <Card title={`关键路径（${paths.length}）`} size="small" styles={{ body: { padding: 0 } }}>
              <ProTable
                rowKey="path_id"
                columns={pathColumns}
                dataSource={paths}
                search={false}
                options={false}
                pagination={{
                  defaultPageSize: 10,
                  pageSizeOptions: [10, 20, 50],
                  showSizeChanger: true,
                  size: 'small',
                }}
                onRow={(record) => ({
                  onClick: () => setSelectedPathId(record.path_id || null),
                  style: {
                    cursor: 'pointer',
                    background: selectedPathId === record.path_id ? '#f3e8ff' : undefined,
                  },
                })}
                size="small"
              />
            </Card>
          </Space>
        </div>
      )}
    </div>
  )
}

export default RiskTransmissionPanel
