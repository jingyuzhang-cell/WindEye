import React, { useEffect, useRef, useState, useCallback, useMemo } from 'react'
import { Alert, Card, Input, Button, Tag, Tooltip, Empty, Spin, Space, Typography, Select } from 'antd'
import { SearchOutlined, TeamOutlined, NodeIndexOutlined, RollbackOutlined } from '@ant-design/icons'
import G6 from '@antv/g6'
import type {
  CommunityDiscoveryStandaloneResponse,
  RestCommunityItem,
  CommunityAggNode,
  CommunityAggEdge,
  Subgraph,
  SubgraphEdge,
  SubgraphNode,
} from '../types/api'
import { COMMUNITY_COLORS, getNodeDisplayName, NODE_TYPE_LABELS, resolveRelationLabel } from './graphStyles'
import EnhancedGraphPanel, { EnhancedGraphPanelHandle } from './EnhancedGraphPanel'
import LegendPanel, { LegendStats } from './LegendPanel'
import GraphFilterBar from './GraphFilterBar'
import { normalizeSubgraphNodes } from '../store/agentStore'
import { filterSubgraph, resolveEdgeRelation } from '../utils/subgraphFilter'

const { Text } = Typography

interface Props {
  data: CommunityDiscoveryStandaloneResponse | null
  isLoading: boolean
  error: string | null
  selectedCommunityId: number | null
  queryVersion?: number
  onSelectCommunity: (communityId: number | null) => void
  onFetch: (seedNames: string[], seedIds?: string[], maxHop?: number) => void
  seedNames?: string[]
  seedIds?: string[]
}

const MEMBER_NODE_SIZE = 24
const COMMUNITY_PALETTE = ['#2855D1', '#722ed1', '#10B981', '#F59E0B', '#EF4444', '#06B6D4', '#EC4899']

/** 社区数字 ID：兼容 communityId=0 与字符串 id（如 "community-0"），避免取色时为 NaN */
function numericCommunityId(source: any): number {
  const raw = source?.communityId ?? source?.id
  const direct = Number(raw)
  if (Number.isFinite(direct)) return direct
  const digits = String(raw ?? '').match(/\d+/)
  return digits ? Number(digits[0]) : 0
}

/** 社区调色板取色：索引始终合法（负数/NaN 兜底），避免 undefined 导致画布填充变黑 */
function communityPaletteColor(source: any): string {
  const id = numericCommunityId(source)
  const idx = ((id % COMMUNITY_PALETTE.length) + COMMUNITY_PALETTE.length) % COMMUNITY_PALETTE.length
  return COMMUNITY_PALETTE[idx]
}

function getNodeDisplayType(node: any): string {
  return node?.type || node?.entityType || node?.entity_type || (node?.labels?.[0]) || ''
}

function getEdgeEndpoint(edge: any, endpoint: 'source' | 'target'): string {
  if (typeof edge[endpoint] === 'object' && edge[endpoint] !== null) {
    return String(edge[endpoint].id || edge[endpoint].name || '')
  }
  return String(edge[endpoint] ?? '')
}

const CommunityDiscoveryPanel: React.FC<Props> = ({
  data,
  isLoading,
  error,
  selectedCommunityId,
  queryVersion,
  onSelectCommunity,
  onFetch,
  seedNames = [],
  seedIds = [],
}) => {
  const [searchText, setSearchText] = useState('')
  const g6ContainerRef = useRef<HTMLDivElement>(null)
  const graphRef = useRef<any>(null)
  const memberGraphRef = useRef<EnhancedGraphPanelHandle>(null)
  const [nodePositions, setNodePositions] = useState<Record<string, { x: number; y: number }>>({})
  // 双击 Reveal 揭示的成员（复用证据子图交互：纯前端，不请求后端）
  const [revealedMemberIds, setRevealedMemberIds] = useState<string[]>([])
  // ── 成员图谱筛选（复用证据子图：草稿 → 确认应用）──
  const [draftCoreId, setDraftCoreId] = useState<string>('all')
  const [coreId, setCoreId] = useState<string>('all')
  const [draftMemberHop, setDraftMemberHop] = useState(2)
  const [memberHop, setMemberHop] = useState(2)
  const [draftMemberTypes, setDraftMemberTypes] = useState<string[]>([])
  const [memberTypes, setMemberTypes] = useState<string[]>([])
  const [draftMemberRels, setDraftMemberRels] = useState<string[]>([])
  const [memberRels, setMemberRels] = useState<string[]>([])

  const communities: RestCommunityItem[] = data?.communities ?? []
  // 展示全部群体卡片（不截断）
  const displayCommunities = communities

  // ── SVG Community Overview Graph (matching RiskReportPanel pattern) ──
  const communityPreviewGraph = useMemo(() => {
    if (!data?.connectedSubgraph) return { nodes: [], edges: [], groups: [], groupHulls: [] }

    const graphNodes: any[] = data.connectedSubgraph.nodes || []
    const graphEdges: any[] = data.connectedSubgraph.edges || []
    const entityMap = data.entityCommunityMap || {}

    // Build communityIdByNode from entityCommunityMap
    const commIdByNode = new Map<string, number>()
    Object.entries(entityMap).forEach(([id, entry]) => {
      if (entry.communityId != null) commIdByNode.set(id, entry.communityId)
    })
    // Also from community memberIds
    communities.forEach((comm) => {
      (comm.memberIds || []).forEach((mid) => {
        if (!commIdByNode.has(mid)) commIdByNode.set(mid, comm.communityId)
      })
    })

    const maxPreviewNodes = Math.max(72, Math.min(120, communities.length * 16))
    const normalizedNodes = graphNodes.map((node: any, index: number) => {
      const id = String(node.id || getNodeDisplayName(node) || index)
      const name = getNodeDisplayName(node) || id
      return {
        id, name,
        type: getNodeDisplayType(node),
        communityId: commIdByNode.get(id) ?? commIdByNode.get(name),
        isSeed: data.seedNodes?.some((s: any) => String(s.id) === id || s.name === name),
        degree: 0, radius: 2.1, x: 50, y: 50,
      }
    })

    const rawGroups = new Map<string, any[]>()
    normalizedNodes.forEach((node: any) => {
      const key = node.communityId !== undefined ? String(node.communityId) : 'unknown'
      rawGroups.set(key, [...(rawGroups.get(key) || []), node])
    })

    const groupOrder = Array.from(rawGroups.entries()).sort((a, b) => {
      if (a[0] === 'unknown') return 1; if (b[0] === 'unknown') return -1
      return Number(a[0]) - Number(b[0])
    })
    const selectedById = new Map<string, any>()
    const perGroupFloor = Math.max(4, Math.floor(maxPreviewNodes / Math.max(groupOrder.length, 1)))
    groupOrder.forEach(([, group]) => {
      const sorted = [...group].sort((a: any, b: any) => {
        if (a.isSeed && !b.isSeed) return -1; if (!a.isSeed && b.isSeed) return 1
        return a.name.localeCompare(b.name, 'zh-Hans-CN')
      })
      sorted.slice(0, perGroupFloor).forEach((node: any) => selectedById.set(node.id, node))
    })

    const nodes: any[] = Array.from(selectedById.values())
    const nodeById = new Map<string, any>(nodes.map((n: any) => [n.id, n]))
    const nodeByName = new Map<string, any>(nodes.map((n: any) => [n.name, n]))
    const edges: any[] = graphEdges
      .map((edge: any) => {
        const src = getEdgeEndpoint(edge, 'source')
        const tgt = getEdgeEndpoint(edge, 'target')
        const source = nodeById.get(src) || nodeByName.get(src)
        const target = nodeById.get(tgt) || nodeByName.get(tgt)
        if (!source || !target || source.id === target.id) return null
        return { id: edge.id || `${source.id}-${target.id}`, source, target, relation: edge.relation || edge.type || edge.label || '' }
      })
      .filter(Boolean).slice(0, 120)

    edges.forEach((edge: any) => { edge.source.degree = (edge.source.degree || 0) + 1; edge.target.degree = (edge.target.degree || 0) + 1 })
    nodes.forEach((node: any) => {
      node.radius = node.isSeed ? Math.min(3.8, 2.5 + Math.sqrt(node.degree || 1) * 0.35) : Math.min(2.55, 1.35 + Math.sqrt(node.degree || 1) * 0.24)
    })

    const grouped = new Map<string, any[]>()
    nodes.forEach((node: any) => {
      const key = node.communityId !== undefined ? String(node.communityId) : 'unknown'
      grouped.set(key, [...(grouped.get(key) || []), node])
    })
    const groups = Array.from(grouped.entries()).sort((a, b) => {
      if (a[0] === 'unknown') return 1; if (b[0] === 'unknown') return -1
      return b[1].length - a[1].length
    })
    const groupRadii = groups.map(([key, group]) => {
      if (groups.length === 1) return 24.0
      if (key === 'unknown') return 8.0
      return Math.max(9.0, Math.min(26.0, Math.sqrt(group.length) * 3.8))
    })

    const centers = groups.map(([key, group], i) => {
      if (groups.length === 1) return { x: 50, y: 50 }
      if (key === 'unknown') return { x: 50, y: 88 }
      const angle = (i * 2 * Math.PI) / Math.max(1, groups.length - (groups.some(([k]) => k === 'unknown') ? 1 : 0))
      return { x: 50 + Math.cos(angle) * 28, y: 45 + Math.sin(angle) * 24 }
    })

    // Relaxation
    if (groups.length > 1) {
      for (let iter = 0; iter < 60; iter++) {
        for (let i = 0; i < groups.length; i++) {
          const c_i = centers[i]; const r_i = groupRadii[i]
          let fx = 0, fy = 0
          for (let j = 0; j < groups.length; j++) {
            if (i === j) continue
            const c_j = centers[j]; const r_j = groupRadii[j]
            const dx = c_i.x - c_j.x; const dy = c_i.y - c_j.y
            const dist = Math.sqrt(dx * dx + dy * dy) || 1
            const minDist = r_i + r_j + 7.5
            if (dist < minDist) { const force = (minDist - dist) / dist; fx += dx * force * 0.45; fy += dy * force * 0.45 }
          }
          fx += (50 - c_i.x) * 0.08; fy += (46 - c_i.y) * 0.08
          c_i.x += fx; c_i.y += fy
          const margin = r_i + 3.0
          c_i.x = Math.max(margin, Math.min(100 - margin, c_i.x))
          c_i.y = Math.max(margin + 5.0, Math.min(100 - margin - 5.0, c_i.y))
        }
      }
    }

    groups.forEach(([key, group], groupIndex) => {
      const center = centers[groupIndex]; const r_i = groupRadii[groupIndex]
      const sortedGroup = [...group].sort((a: any, b: any) => {
        if (a.isSeed && !b.isSeed) return -1; if (!a.isSeed && b.isSeed) return 1
        return (b.degree || 0) - (a.degree || 0)
      })
      const anchor = sortedGroup[0]; const orbitNodes = sortedGroup.slice(1)
      if (anchor) { anchor.x = center.x; anchor.y = center.y }
      const orbitRadiusX = r_i * 0.72; const orbitRadiusY = r_i * 0.62
      if (orbitNodes.length <= 10) {
        orbitNodes.forEach((node: any, index: number) => {
          const angle = (Math.PI * 2 * index) / Math.max(1, orbitNodes.length) - Math.PI / 2
          node.x = Math.max(4, Math.min(96, center.x + Math.cos(angle) * orbitRadiusX))
          node.y = Math.max(4, Math.min(96, center.y + Math.sin(angle) * orbitRadiusY))
        })
      } else {
        const innerCount = Math.floor(orbitNodes.length * 0.35); const outerCount = orbitNodes.length - innerCount
        orbitNodes.forEach((node: any, index: number) => {
          if (index < innerCount) {
            const angle = (Math.PI * 2 * index) / Math.max(1, innerCount) - Math.PI / 2
            node.x = Math.max(4, Math.min(96, center.x + Math.cos(angle) * orbitRadiusX * 0.48))
            node.y = Math.max(4, Math.min(96, center.y + Math.sin(angle) * orbitRadiusY * 0.48))
          } else {
            const outerIndex = index - innerCount
            const angle = (Math.PI * 2 * outerIndex) / Math.max(1, outerCount) - Math.PI / 2
            node.x = Math.max(4, Math.min(96, center.x + Math.cos(angle) * orbitRadiusX))
            node.y = Math.max(4, Math.min(96, center.y + Math.sin(angle) * orbitRadiusY))
          }
        })
      }
    })

    nodes.forEach((node: any) => {
      const moved = nodePositions[node.id]
      if (moved) { node.x = moved.x; node.y = moved.y }
    })

    const groupHulls = groups.map(([key, group]) => {
      const xs = group.map((n: any) => n.x); const ys = group.map((n: any) => n.y)
      const minX = Math.min(...xs); const maxX = Math.max(...xs)
      const minY = Math.min(...ys); const maxY = Math.max(...ys)
      return { key, nodes: group, cx: (minX + maxX) / 2, cy: (minY + maxY) / 2, rx: Math.max(8, (maxX - minX) / 2 + 4.5), ry: Math.max(7, (maxY - minY) / 2 + 4) }
    })

    return { nodes, edges, groups, groupHulls }
  }, [data, communities, nodePositions])

  // Reset positions when data changes
  useEffect(() => { setNodePositions({}) }, [data])

  useEffect(() => {
    if (queryVersion === undefined) return
    setSearchText('')
    setNodePositions({})
  }, [queryVersion])

  // ── G6 Community Overview Graph ──
  useEffect(() => {
    if (selectedCommunityId != null || !g6ContainerRef.current) return
    const container = g6ContainerRef.current
    if (graphRef.current) { graphRef.current.destroy(); graphRef.current = null }

    // Use community-level graph if available (communities as nodes, inter-community edges)
    const commGraph = data?.communityGraph
    const hasCommunityGraph = commGraph && commGraph.nodes?.length > 0

    let g6Nodes: any[]
    let g6Edges: any[]

    if (hasCommunityGraph) {
      // Community-level overview
      g6Nodes = commGraph!.nodes.map((cn: any) => ({
        id: String(cn.id ?? cn.communityId ?? ''),
        label: String(cn.name || cn.label || `群体 #${numericCommunityId(cn)}`).slice(0, 10),
        size: Math.max(24, Math.min(60, (cn.size || cn.memberCount || 10) * 1.2)),
        style: {
          fill: communityPaletteColor(cn),
          fillOpacity: 0.8,
          stroke: communityPaletteColor(cn),
          lineWidth: 2,
        },
        _communityId: numericCommunityId(cn),
        _name: cn.name || cn.label,
        _size: cn.size || cn.memberCount,
        _density: cn.density,
        _layer: cn.dominantLayer,
      }))
      g6Edges = (commGraph!.edges || []).map((ce: any, i: number) => ({
        id: ce.id || `cge-${i}`,
        source: String(ce.source || ce.sourceCommunityId || ''),
        target: String(ce.target || ce.targetCommunityId || ''),
        style: {
          stroke: ce.riskLevel === 'high' ? '#f5222d' : ce.riskLevel === 'medium' ? '#faad14' : '#cbd5e1',
          lineWidth: Math.max(1, Math.min(4, (ce.weight || ce.relationCount || 1) * 0.5)),
          opacity: 0.7,
        },
        _weight: ce.weight || ce.relationCount,
        _riskLevel: ce.riskLevel,
      }))
    } else if (communityPreviewGraph.nodes.length > 0) {
      // Fallback: entity-level preview
      g6Nodes = communityPreviewGraph.nodes.map((n: any) => ({
        id: n.id,
        label: n.name?.length > 8 ? n.name.slice(0, 6) + '..' : n.name,
        size: n.isSeed ? 24 : Math.max(10, n.radius * 5),
        style: {
          fill: n.communityId != null ? communityPaletteColor(n) : '#94a3b8',
          fillOpacity: n.communityId != null ? 0.6 : 1,
          stroke: n.communityId != null ? communityPaletteColor(n) : '#94a3b8',
          lineWidth: n.isSeed ? 2.5 : 1.2,
        },
        _communityId: n.communityId,
        _isSeed: n.isSeed,
        _name: n.name,
      }))
      g6Edges = communityPreviewGraph.edges.map((e: any, i: number) => ({
        id: e.id || `ce-${i}`,
        source: e.source?.id || e.source,
        target: e.target?.id || e.target,
      }))
    } else {
      return
    }

    const graph = new G6.Graph({
      container,
      width: container.clientWidth || 400,
      height: container.clientHeight || 300,
      layout: {
        type: 'force',
        preventOverlap: true,
        nodeSize: hasCommunityGraph ? 46 : 32,
        // 收紧斥力/距离，避免群体节点被推得太散
        nodeStrength: hasCommunityGraph ? -80 : -50,
        edgeStrength: hasCommunityGraph ? 0.5 : 0.4,
        linkDistance: hasCommunityGraph ? 95 : 55,
        collideStrength: 1,
        alpha: 0.8,
        alphaDecay: 0.028,
      },
      modes: { default: ['drag-canvas', 'zoom-canvas', 'drag-node'] },
      defaultNode: {
        type: 'circle',
        size: 16,
        labelCfg: { style: { fontSize: hasCommunityGraph ? 11 : 9, fill: '#475569', fontWeight: 600 }, position: 'bottom', offset: 6 },
      },
      defaultEdge: {
        type: 'line',
        style: { stroke: '#cbd5e1', lineWidth: 1, opacity: 0.6 },
      },
      fitView: true,
      fitViewPadding: 30,
      animate: true,
    })

    graph.data({ nodes: g6Nodes, edges: g6Edges })

    graph.on('node:click', (e: any) => {
      const model = e.item?.getModel()
      if (model?._communityId != null) {
        onSelectCommunity(model._communityId)
      }
    })

    graph.render()
    graphRef.current = graph
    return () => { if (graphRef.current) { graphRef.current.destroy(); graphRef.current = null } }
  }, [communityPreviewGraph, data?.communityGraph, selectedCommunityId, onSelectCommunity])
  const buildMemberGraphData = useCallback((communityId: number) => {
    if (!data?.connectedSubgraph) return { nodes: [], edges: [] }
    const { nodes: allNodes, edges: allEdges } = data.connectedSubgraph
    const selectedComm = communities.find((c) => c.communityId === communityId)
    if (!selectedComm) return { nodes: [], edges: [] }
    const memberIdSet = new Set(selectedComm.memberIds || [])
    if (memberIdSet.size === 0 && selectedComm.topEntities) selectedComm.topEntities.forEach((e) => memberIdSet.add(e.id))
    selectedComm.coreNodes?.forEach((e) => memberIdSet.add(e.id))
    selectedComm.bridgeNodes?.forEach((e) => memberIdSet.add(e.id))
    const bridgeIdSet = new Set(
      (selectedComm.bridgeNodes || []).map((b: any) => String(b.id || b.element_id || '')),
    )

    const memberNodes = (allNodes || []).filter((n: any) => memberIdSet.has(String(n.id || n.element_id || '')))
    // 内部边：两端都是成员
    const memberEdges = (allEdges || []).filter((e: any) => {
      const src = String(e.source || e.start || '')
      const tgt = String(e.target || e.end || '')
      return memberIdSet.has(src) && memberIdSet.has(tgt)
    })
    // 桥接关系：桥接节点连向群体外节点的边（每个桥接节点最多展示 5 条）
    const bridgeExternalCount: Record<string, number> = {}
    const bridgeEdges = (allEdges || []).filter((e: any) => {
      const src = String(e.source || e.start || '')
      const tgt = String(e.target || e.end || '')
      if (memberIdSet.has(src) && memberIdSet.has(tgt)) return false
      const bridgeId = bridgeIdSet.has(src) ? src : bridgeIdSet.has(tgt) ? tgt : ''
      if (!bridgeId) return false
      bridgeExternalCount[bridgeId] = (bridgeExternalCount[bridgeId] || 0) + 1
      return bridgeExternalCount[bridgeId] <= 5
    })
    // 外部节点：桥接边对端（不在成员集合内）
    const externalNodeIdSet = new Set<string>()
    bridgeEdges.forEach((e: any) => {
      const src = String(e.source || e.start || '')
      const tgt = String(e.target || e.end || '')
      if (!memberIdSet.has(src)) externalNodeIdSet.add(src)
      if (!memberIdSet.has(tgt)) externalNodeIdSet.add(tgt)
    })
    const externalNodes = (allNodes || []).filter((n: any) =>
      externalNodeIdSet.has(String(n.id || n.element_id || '')),
    )
    const entityMap = data.entityCommunityMap || {}
    const nodes = [...memberNodes, ...externalNodes].map((n: any) => {
      const nid = String(n.id || n.element_id || '')
      const entry = entityMap[nid]
      const riskLevel = entry?.riskLevel
      const role = entry?.role || (selectedComm.coreNodes?.some((c) => c.id === nid) ? 'core' : selectedComm.bridgeNodes?.some((c) => c.id === nid) ? 'bridge' : 'member')
      return {
        id: nid,
        label: getNodeDisplayName(n) || nid,
        nodeType: n.type || entry?.type || 'COMPANY',
        riskLevel,
        role,
        isExternal: externalNodeIdSet.has(nid),
        size: role === 'core' ? MEMBER_NODE_SIZE + 8 : role === 'bridge' ? MEMBER_NODE_SIZE + 4 : MEMBER_NODE_SIZE,
        communityId,
      }
    })
    const allMemberEdges = [...memberEdges, ...bridgeEdges]
    const uniqueEdges = allMemberEdges.map((e: any, i: number) => ({
      id: e.id || e.element_id || `me-${i}`,
      source: String(e.source || e.start || ''),
      target: String(e.target || e.end || ''),
      label: e.relation || e.type || e.label || '',
    }))
    return { nodes, edges: uniqueEdges }
  }, [data, communities])

  // ── Member graph rendered with the evidence-subgraph style (EnhancedGraphPanel) ──
  const memberSubgraph = useMemo<Subgraph | null>(() => {
    if (selectedCommunityId == null || !data) return null
    const graphData = buildMemberGraphData(selectedCommunityId)
    if (graphData.nodes.length === 0) return null

    // 与证据子图同套类型/名称归一化（normalizeSubgraphNodes），保持视觉一致
    const nodes: SubgraphNode[] = normalizeSubgraphNodes(
      graphData.nodes.map((n: any) => ({
        id: n.id,
        type: n.nodeType,
        label: n.label,
        name: n.label,
        title: n.label,
        role: n.role,
      })),
    )
    // 归一化会丢弃自定义字段，回填角色/外部标记
    const roleById = new Map(graphData.nodes.map((n: any) => [String(n.id), n]))
    nodes.forEach((nd: any) => {
      const info = roleById.get(String(nd.id))
      if (info) {
        nd._role = info.role
        nd._isExternal = !!info.isExternal
      }
    })
    const edges: SubgraphEdge[] = graphData.edges.map((e: any) => ({
      id: String(e.id),
      source: String(e.source),
      target: String(e.target),
      relation: e.label || 'RELATED',
    }))
    return { nodes, edges, paths: [] }
  }, [selectedCommunityId, data, buildMemberGraphData])

  // 核心/桥接/外部节点 → 复用证据子图强调：核心=蓝框放大必显标签，桥接/外部=浅蓝框
  const memberHighlightIds = useMemo(() => {
    const core: string[] = []
    const bridge: string[] = []
    if (selectedCommunityId == null || !data) return { core, bridge }
    const graphData = buildMemberGraphData(selectedCommunityId)
    graphData.nodes.forEach((n: any) => {
      if (n.role === 'core') core.push(String(n.id))
      else if (n.role === 'bridge' || n.isExternal) bridge.push(String(n.id))
    })
    return { core, bridge }
  }, [selectedCommunityId, data, buildMemberGraphData])

  // ── 成员图谱统计 + 可见图（复用证据子图统计/筛选逻辑）──
  const buildMemberStats = (sub: Subgraph | null): LegendStats | null => {
    if (!sub) return null
    const nodeCounts: Record<string, number> = {}
    for (const n of sub.nodes) {
      const t = n.type || 'Unknown'
      nodeCounts[t] = (nodeCounts[t] || 0) + 1
    }
    const edgeCounts: Record<string, number> = {}
    for (const e of sub.edges) {
      const r = resolveEdgeRelation(e) || 'UNKNOWN'
      edgeCounts[r] = (edgeCounts[r] || 0) + 1
    }
    return { totalNodes: sub.nodes.length, totalEdges: sub.edges.length, nodeCounts, edgeCounts }
  }

  const memberFullStats = useMemo(() => buildMemberStats(memberSubgraph), [memberSubgraph])

  // 核心节点筛选：默认全部核心；无核心节点时 roots 为空 → 全部展示
  const memberFilterResult = useMemo(() => {
    if (!memberSubgraph) return null
    const coreIds = memberHighlightIds.core
    const roots = coreId === 'all' ? coreIds : coreIds.includes(coreId) ? [coreId] : []
    return filterSubgraph(memberSubgraph, {
      roots,
      hopDepth: memberHop,
      nodeTypes: memberTypes,
      relationTypes: memberRels,
      revealedIds: revealedMemberIds,
    })
  }, [memberSubgraph, memberHighlightIds, coreId, memberHop, memberTypes, memberRels, revealedMemberIds])

  const visibleMemberSubgraph = useMemo<Subgraph | null>(
    () => memberFilterResult
      ? { nodes: memberFilterResult.nodes, edges: memberFilterResult.edges, paths: memberFilterResult.paths }
      : null,
    [memberFilterResult],
  )

  const memberVisibleStats = useMemo(() => buildMemberStats(visibleMemberSubgraph), [visibleMemberSubgraph])

  const memberNodeTypeOptions = useMemo(() => {
    const types = new Set<string>()
    for (const n of memberSubgraph?.nodes || []) if (n.type) types.add(n.type)
    return Array.from(types).sort().map((t) => ({ value: t, label: NODE_TYPE_LABELS[t] || t }))
  }, [memberSubgraph])

  const memberRelationTypeOptions = useMemo(() => {
    const rels = new Set<string>()
    for (const e of memberSubgraph?.edges || []) {
      const r = resolveEdgeRelation(e)
      if (r) rels.add(r)
    }
    return Array.from(rels).sort().map((r) => ({ value: r, label: resolveRelationLabel(r) }))
  }, [memberSubgraph])

  const memberCoreOptions = useMemo(() => {
    const idToName = new Map(
      (memberSubgraph?.nodes || []).map((n) => [String(n.id), n.title || n.name || n.label || String(n.id)]),
    )
    return memberHighlightIds.core.map((id) => ({ value: id, label: idToName.get(id) || id }))
  }, [memberSubgraph, memberHighlightIds])
  const hasCoreNodes = memberCoreOptions.length > 0

  const toggleMemberType = useCallback((t: string) => {
    setDraftMemberTypes((prev) => (prev.includes(t) ? prev.filter((x) => x !== t) : [...prev, t]))
  }, [])
  const toggleMemberRel = useCallback((r: string) => {
    setDraftMemberRels((prev) => (prev.includes(r) ? prev.filter((x) => x !== r) : [...prev, r]))
  }, [])
  const applyMemberFilters = useCallback(() => {
    setMemberHop(draftMemberHop)
    setCoreId(draftCoreId)
    setMemberTypes(draftMemberTypes)
    setMemberRels(draftMemberRels)
  }, [draftMemberHop, draftCoreId, draftMemberTypes, draftMemberRels])
  const resetMemberFilters = useCallback(() => {
    setDraftCoreId('all'); setCoreId('all')
    setDraftMemberHop(2); setMemberHop(2)
    setDraftMemberTypes([]); setMemberTypes([])
    setDraftMemberRels([]); setMemberRels([])
  }, [])
  const hasPendingMemberChanges = useMemo(() => {
    const setEq = (a: string[], b: string[]) =>
      JSON.stringify([...a].sort()) === JSON.stringify([...b].sort())
    return (
      draftMemberHop !== memberHop ||
      draftCoreId !== coreId ||
      !setEq(draftMemberTypes, memberTypes) ||
      !setEq(draftMemberRels, memberRels)
    )
  }, [draftMemberHop, memberHop, draftCoreId, coreId, draftMemberTypes, memberTypes, draftMemberRels, memberRels])
  const hasMemberFilter =
    memberHop !== 2 || coreId !== 'all' || memberTypes.length > 0 || memberRels.length > 0 ||
    draftMemberHop !== 2 || draftCoreId !== 'all' || draftMemberTypes.length > 0 || draftMemberRels.length > 0

  // 切换群体时清空 Reveal 状态与筛选
  useEffect(() => {
    setRevealedMemberIds([])
    setDraftCoreId('all')
    setCoreId('all')
    setDraftMemberHop(2)
    setMemberHop(2)
    setDraftMemberTypes([])
    setMemberTypes([])
    setDraftMemberRels([])
    setMemberRels([])
  }, [selectedCommunityId])

  // 双击 Reveal：从已加载的成员边中揭示一跳邻居（与证据子图同交互，不发请求）
  const handleMemberNodeDoubleClick = useCallback((nodeId: string) => {
    if (!memberSubgraph) return
    const neighbors = memberSubgraph.edges
      .filter((e) => String(e.source) === nodeId || String(e.target) === nodeId)
      .map((e) => (String(e.source) === nodeId ? String(e.target) : String(e.source)))
    if (neighbors.length > 0) {
      setRevealedMemberIds((prev) => Array.from(new Set([...prev, ...neighbors])))
    }
  }, [memberSubgraph])

  const handleMemberCanvasClick = useCallback(() => {
    setRevealedMemberIds([])
  }, [])

  // Keep the member graph in sync when the underlying data changes
  useEffect(() => {
    if (visibleMemberSubgraph && memberGraphRef.current) {
      memberGraphRef.current.refresh(
        visibleMemberSubgraph,
        [],
        memberHighlightIds.core,
        Array.from(new Set([...memberHighlightIds.bridge, ...revealedMemberIds])),
      )
    }
  }, [visibleMemberSubgraph, memberHighlightIds, revealedMemberIds])

  // Keep the G6 canvas in sync with container size changes (window resize / panel layout changes)
  useEffect(() => {
    const container = g6ContainerRef.current
    if (!container) return
    const handleResize = () => {
      const graph = graphRef.current
      if (!graph || container.clientWidth === 0 || container.clientHeight === 0) return
      graph.changeSize(container.clientWidth, container.clientHeight)
      try { graph.fitView(30) } catch {}
    }
    const resizeObserver = new ResizeObserver(handleResize)
    resizeObserver.observe(container)
    return () => resizeObserver.disconnect()
  }, [data, selectedCommunityId])

  const handleSearch = () => {
    const names = searchText.split(/[,，、\s]+/).map((s) => s.trim()).filter(Boolean)
    if (names.length > 0) onFetch(names, [], 3)
  }

  // ── Render ──
  if (error) {
    return <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', height: '100%', flexDirection: 'column', gap: 12 }}><Text type="danger">{error}</Text><Button onClick={() => onFetch(seedNames, seedIds)}>重试</Button></div>
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', width: '100%', height: '100%', overflow: 'hidden' }}>
      {isLoading ? (
        <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center' }}><Spin tip="正在分析群体结构..." /></div>
      ) : !data ? (
        <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center' }}><Empty description="输入风险主体名称，系统将自动发现关联群体" /></div>
      ) : (
        <>
          {/* Summary bar */}
          <div style={{ padding: '6px 16px', borderBottom: '1px solid #f1f5f9', flexShrink: 0, display: 'flex', alignItems: 'center', gap: 16 }}>
            {selectedCommunityId != null ? (
              <>
                <Button size="small" icon={<RollbackOutlined />} onClick={() => onSelectCommunity(null)}>返回群体总览</Button>
                <Text type="secondary" style={{ fontSize: 12 }}>群体 #{selectedCommunityId} — 成员图谱</Text>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10, marginLeft: 'auto', fontSize: 11, color: '#64748b' }}>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                    <span style={{ width: 10, height: 10, borderRadius: '50%', border: '3px solid #2855D1', display: 'inline-block' }} />核心（群体内枢纽）
                  </span>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                    <span style={{ width: 10, height: 10, borderRadius: '50%', border: '2px solid #1890FF', display: 'inline-block' }} />桥接/跨群体关联
                  </span>
                </span>
              </>
            ) : (
              <>
                <Text type="secondary" style={{ fontSize: 12 }}><TeamOutlined /> {data.summary?.communityCount ?? 0} 个群体</Text>
                <Text type="secondary" style={{ fontSize: 12 }}><NodeIndexOutlined /> {data.summary?.nodeCount ?? 0} 节点 / {data.summary?.edgeCount ?? 0} 边</Text>
                <Text type="secondary" style={{ fontSize: 12 }}>算法: {data.selectedMethod}</Text>
              </>
            )}
          </div>

          {/* Community cards */}
          {selectedCommunityId == null && communities.length > 0 && (
            <div style={{ flex: '0 0 auto', maxHeight: '34%', overflowX: 'hidden', overflowY: 'auto', padding: '8px 16px', borderBottom: '1px solid #f1f5f9', display: 'flex', flexWrap: 'wrap', gap: 8, alignContent: 'flex-start' }}>
              {displayCommunities.map((comm) => {
                const isSelected = false
                const color =
                  COMMUNITY_COLORS[
                    ((comm.communityId % COMMUNITY_COLORS.length) + COMMUNITY_COLORS.length) %
                      COMMUNITY_COLORS.length
                  ]
                return (
                  <Card key={comm.communityId} size="small" hoverable style={{ cursor: 'pointer', minWidth: 150, maxWidth: 190, flexShrink: 0, borderColor: isSelected ? color : undefined, borderWidth: isSelected ? 2 : 1, background: isSelected ? `${color}08` : undefined }} styles={{ body: { padding: '8px 10px' } }} onClick={() => onSelectCommunity(comm.communityId)}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 4 }}>
                      <span style={{ width: 10, height: 10, borderRadius: '50%', flexShrink: 0, background: color }} />
                      <Text strong style={{ fontSize: 12 }}>#{comm.communityId}</Text>
                      <Tag style={{ marginLeft: 'auto', fontSize: 10, padding: '0 4px' }}>{comm.size}</Tag>
                    </div>
                    <div style={{ display: 'flex', gap: 8, marginBottom: 2 }}>
                      <Text type="secondary" style={{ fontSize: 10 }}>核心:{comm.coreNodes?.length ?? 0}</Text>
                      <Text type="secondary" style={{ fontSize: 10 }}>桥接:{comm.bridgeNodes?.length ?? 0}</Text>
                    </div>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 2 }}>
                      {(comm.topEntities || comm.coreNodes || []).slice(0, 3).map((e: any) => (
                        <Tag key={e.id || e.name} style={{ fontSize: 9, maxWidth: 100, overflow: 'hidden', textOverflow: 'ellipsis', margin: 0, padding: '0 4px' }}>{e.name || e.id}</Tag>
                      ))}
                    </div>
                  </Card>
                )
              })}
            </div>
          )}

          {/* Graph area */}
          <div style={{ flex: 1, position: 'relative', overflow: 'hidden' }}>
            {selectedCommunityId != null ? (
              <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
                {memberVisibleStats && memberVisibleStats.totalNodes > 0 && (
                  <LegendPanel
                    stats={memberVisibleStats}
                    fullStats={memberFullStats}
                    loadedNodes={memberSubgraph?.nodes.length ?? 0}
                    loadedEdges={memberSubgraph?.edges.length ?? 0}
                    selectedNodeTypes={draftMemberTypes}
                    selectedRelationTypes={draftMemberRels}
                    onToggleNodeType={toggleMemberType}
                    onToggleRelationType={toggleMemberRel}
                    onHighlight={(cat) => memberGraphRef.current?.applyHighlight(cat)}
                    truncated={memberFilterResult?.stats.truncated ?? false}
                  />
                )}
                <GraphFilterBar
                  hopDepth={draftMemberHop}
                  onHopDepthChange={setDraftMemberHop}
                  nodeTypes={draftMemberTypes}
                  onNodeTypesChange={setDraftMemberTypes}
                  relationTypes={draftMemberRels}
                  onRelationTypesChange={setDraftMemberRels}
                  nodeTypeOptions={memberNodeTypeOptions}
                  relationTypeOptions={memberRelationTypeOptions}
                  onApply={applyMemberFilters}
                  onReset={resetMemberFilters}
                  hasPendingChanges={hasPendingMemberChanges}
                  hasFilter={hasMemberFilter}
                  disabled={!memberSubgraph}
                  extraField={
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      <span style={{ fontSize: 12, fontWeight: 600, color: '#475569', whiteSpace: 'nowrap' }}>核心节点</span>
                      <Select
                        size="middle"
                        value={draftCoreId}
                        onChange={setDraftCoreId}
                        disabled={!hasCoreNodes}
                        options={[
                          { value: 'all', label: hasCoreNodes ? '全部核心节点' : '无核心节点（全部展示）' },
                          ...memberCoreOptions,
                        ]}
                        style={{ minWidth: 200 }}
                      />
                    </div>
                  }
                />
                <div style={{ flex: 1, position: 'relative', overflow: 'hidden' }}>
                  <EnhancedGraphPanel
                    key={selectedCommunityId}
                    ref={memberGraphRef}
                    subgraph={visibleMemberSubgraph}
                    alignmentFeatures={[]}
                    queryVersion={selectedCommunityId}
                    onNodeDoubleClick={(nodeId) => handleMemberNodeDoubleClick(nodeId)}
                    onCanvasClick={handleMemberCanvasClick}
                  />
                </div>
              </div>
            ) : communityPreviewGraph.nodes.length > 0 ? (
              <div ref={g6ContainerRef} style={{ width: '100%', height: '100%' }} />
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', height: '100%', gap: 12 }}>
                <Empty
                  description={
                    data?.fallbackReason
                      ? `未发现群体关系：${data.fallbackReason}`
                      : (data as any)?.reason
                        ? `群体检测失败：${(data as any).reason}`
                        : '未发现群体关系'
                  }
                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                />
                {data?.warnings?.length ? (
                  <Alert type="warning" showIcon message={data.warnings.join('；')} style={{ maxWidth: 400 }} />
                ) : null}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  )
}

export default CommunityDiscoveryPanel
