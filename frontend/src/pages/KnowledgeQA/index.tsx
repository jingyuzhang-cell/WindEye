import React, { useRef, useState, useCallback, useEffect, useMemo } from 'react'
import { PageContainer } from '@ant-design/pro-components'
import { Segmented, App, Drawer, Tag, Spin } from 'antd'
import { WorkspaceContainer } from './components/WorkspaceContainer'
import { EnhancedGraphPanel, EnhancedGraphPanelHandle } from './components/EnhancedGraphPanel'
import GlobalCommunityGraph from './components/GlobalCommunityGraph'
import RiskReportPanel from './components/RiskReportPanel'
import RiskTransmissionPanel from './components/RiskTransmissionPanel'
import CommunityDiscoveryPanel from './components/CommunityDiscoveryPanel'
import GraphFilterBar from './components/GraphFilterBar'
import LegendPanel, { LegendStats } from './components/LegendPanel'
import { ChatSidebar } from './components/ChatSidebar'
import { useAgentStore, normalizeSubgraphNodes, normalizeSubgraphEdges, type RightPanelMode } from './store/agentStore'
import { useChatStore } from './store/chatStore'
import { DESIGN_TOKENS } from './styles/constants'
import { NODE_TYPE_COLORS, NODE_TYPE_LABELS, RISK_LEVEL_VISUAL, resolveRelationLabel, getNodeDisplayName } from './components/graphStyles'
import { filterSubgraph, resolveEdgeRelation } from './utils/subgraphFilter'
import type { SubgraphNode, Subgraph } from './types/api'

type AttributeRow = {
  key: string
  label: string
  value: string
}

const ATTRIBUTE_LABELS: Record<string, string> = {
  entity_id: '实体ID',
  id: '实体ID',
  COMPANY_ID: '企业ID',
  COMPANY_NM: '公司名称',
  COMPANY_NAME: '公司名称',
  COMPANY_NM_OLD: '企业曾用名',
  COMPANY_TYPE_LIST: '企业类型',
  ENTITY_ROLE: '实体角色',
  FACTOR_INFO: '因子信息',
  IS_REVOKE: '是否吊销',
  NODE_ID: '节点ID',
  N_TYPE: '节点类型',
  ORGNUM: '统一社会信用代码',
  ORG_FORM: '组织形式',
  PERIOD_INFO: '期间信息',
  PERSON_ID: '人员ID',
  PERSON_NM: '人员姓名',
  PERSON_NAME: '人员姓名',
  REGULATOR_NM: '监管机构名称',
  REG_CAPITAL: '注册资本',
  REG_CD: '注册代码',
  REG_DT: '注册日期',
  RISK_LIST: '风险列表',
  SECINNER_ID: '证券内部ID',
  SECURITY_CD: '证券代码',
  SECURITY_NM: '证券名称',
  SECURITY_TYPE: '证券类型',
  STATUS_SEC: '证券状态',
  TIME_ANCHOR: '时间锚点',
  TIME_TYPE: '时间类型',
  action_type: '动作类型',
  alias: '别名',
  aliases: '别名列表',
  canonical_name: '规范名称',
  compliance_tag: '合规标签',
  confidence: '置信度',
  content: '条款内容',
  created_at: '创建时间',
  definition: '定义',
  e_id: '事件ID',
  e_text: '事件文本',
  event_category: '事件分类',
  extraction_method: '抽取方法',
  factor_nm: '因子名称',
  fallback_generated: '兜底生成',
  fallback_reason: '兜底原因',
  feature_type: '特征类型',
  kg_id: '图谱ID',
  kg_node_id: '图谱节点ID',
  keywords: '关键词',
  last_seen: '最近出现时间',
  layer: '图谱层级',
  name: '名称',
  normalized_alias: '规范化别名',
  prop: '属性',
  risk_domain: '风险领域',
  source: '来源',
  text: '文本内容',
  title: '标题',
  label: '标签',
  updated_at: '更新时间',
  violation_type: '违规类型',
  标准化时间: '标准化时间',
  標準化時間: '标准化时间',
  STATUS: '状态',
  LEGAL_PERSON: '法定代表人',
  LEGAL_REPRESENTATIVE: '法定代表人',
  ESTABLISH_DATE: '成立日期',
  INDUSTRY: '所属行业',
  ADDRESS: '注册地址',
  CREDIT_CODE: '统一社会信用代码',
  RISK_INFO: '风险信息',
  WARNING_NUM: '预警次数',
  EVENT_TYPE: '事件类型',
  EVENT_DATE: '事件日期',
  AMOUNT: '金额',
  POSITION: '职位',
  role: '角色',
  score: '匹配分数',
  risk_level: '风险等级',
  compliance_score: '合规总分',
  entity_type: '实体类型',
  type: '实体类型',
}

const HIDDEN_ATTRIBUTE_KEYS = new Set([
  'raw',
  'properties',
  'embedding',
  'vector',
  'graph_embedding',
  'semantic_embedding',
  'poster',
  'poster_url',
])

function formatAttributeValue(value: unknown): string {
  if (value === undefined || value === null || value === '') return ''
  if (Array.isArray(value)) return value.map(formatAttributeValue).filter(Boolean).join('、')
  if (typeof value === 'object') {
    try {
      const entries = Object.entries(value as Record<string, unknown>)
        .filter(([, v]) => v !== undefined && v !== null && v !== '')
      return entries.map(([k, v]) => `${ATTRIBUTE_LABELS[k] || k}: ${formatAttributeValue(v)}`).join('；')
    } catch {
      return ''
    }
  }
  return String(value)
}

function getNodeAttributes(node: SubgraphNode): AttributeRow[] {
  const props = (node.properties || {}) as Record<string, unknown>
  const fields: Record<string, unknown> = {
    entity_id: node.id,
    entity_type: node.entity_type || node.entityType || node.type,
    ...props,
    risk_level: node.risk_level,
    compliance_score: node.compliance_score,
    score: node.score,
  }

  const displayName = node.title || node.zh_name || node.name || node.label || node.id
  const seen = new Set<string>()
  return Object.entries(fields)
    .filter(([key, value]) => {
      if (HIDDEN_ATTRIBUTE_KEYS.has(key)) return false
      if (value === undefined || value === null || value === '') return false
      const text = formatAttributeValue(value)
      if (!text || (key !== 'entity_id' && text === String(displayName))) return false
      if (seen.has(key)) return false
      seen.add(key)
      return true
    })
    .map(([key, value]) => ({
      key,
      label: ATTRIBUTE_LABELS[key] || key.replace(/_/g, ' '),
      value: formatAttributeValue(value),
    }))
}

// Extract entity names from query text and match against graph nodes
function extractSubjectEntityIds(query: string, nodes: { id: string; title?: string; name?: string; zh_name?: string }[]): string[] {
  if (!query || nodes.length === 0) return []
  const matched: string[] = []

  for (const node of nodes) {
    const nodeId = String(node.id)
    const names = [node.title, node.name, node.zh_name, (node as any).zhTitle].filter(Boolean) as string[]
    for (const name of names) {
      if (name.length >= 2 && query.includes(name)) {
        matched.push(nodeId)
        break
      }
    }
  }

  // If no direct match, try extracting entities from query with common patterns
  if (matched.length === 0) {
    // Match《书名号》patterns
    const bookMatches = query.match(/《([^》]{2,30})》/g)
    if (bookMatches) {
      for (const m of bookMatches) {
        const name = m.replace(/[《》]/g, '')
        for (const node of nodes) {
          const nodeId = String(node.id)
          const nodeNames = [node.title, node.name, node.zh_name, (node as any).zhTitle].filter(Boolean) as string[]
          if (nodeNames.some((n) => n.includes(name) || name.includes(n))) {
            if (!matched.includes(nodeId)) matched.push(nodeId)
          }
        }
      }
    }

    // Match company name patterns (ending with 公司/集团/有限 etc)
    if (matched.length === 0) {
      const companyMatches = query.match(/([一-龥]{2,15}(?:有限|股份|集团|科技|实业|投资|控股)?(?:公司|企业|集团|中心|所))/g)
      if (companyMatches) {
        for (const name of companyMatches) {
          for (const node of nodes) {
            const nodeId = String(node.id)
            const nodeNames = [node.title, node.name, node.zh_name, (node as any).zhTitle].filter(Boolean) as string[]
            if (nodeNames.some((n) => n.includes(name) || name.includes(n.slice(0, 10)))) {
              if (!matched.includes(nodeId)) matched.push(nodeId)
            }
          }
        }
      }
    }
  }

  return matched
}

// Find 1-hop neighbor IDs for given node IDs
function findNeighborIds(nodeIds: string[], edges: { source: string; target: string }[]): string[] {
  if (nodeIds.length === 0 || edges.length === 0) return []
  const idSet = new Set(nodeIds.map(String))
  const neighbors = new Set<string>()
  for (const e of edges) {
    const src = String(e.source)
    const tgt = String(e.target)
    if (idSet.has(src) && !idSet.has(tgt)) neighbors.add(tgt)
    if (idSet.has(tgt) && !idSet.has(src)) neighbors.add(src)
  }
  return Array.from(neighbors)
}

export interface KnowledgeQAProps {
  /** 独立面板模式：隐藏会话侧栏与问答框，仅展示右侧分析面板 */
  hideChat?: boolean;
}

const KnowledgeQA: React.FC<KnowledgeQAProps> = ({ hideChat = false }) => {
  const { message } = App.useApp()
  const {
    messages,
    currentSubgraph,
    alignmentFeatures,
    isLoading,
    sendUnifiedMessage,
    clearHistory,
    pendingRecommendations,
    clarifyMessage,
    activeRightPanel,
    riskReport,
    riskStages,
    riskCommunity,
    riskEntityCommunityMap,
    resolvedEntities,
    riskScores,
    governancePlan,
    complianceScores,
    riskTransmission,
    error,
    retryRiskQuery,
    expandedCommunityResult,
    expandedCommunityId,
    selectedRiskPathId,
    communityDiscoveryData,
    communityDiscoveryLoading,
    communityDiscoveryError,
    selectedCommunityId,
    fetchCommunityDiscovery,
    fetchRiskPathsStandalone,
    roundId,
    revealedNodeIds,
    expandSubgraphNode,
    subgraphStats,
  } = useAgentStore()

  const { activeSessionId, updateCurrentSession, getActiveSession, createNewSession } =
    useChatStore()

  const graphRef = useRef<EnhancedGraphPanelHandle>(null)
  const [highlightedEntity, setHighlightedEntity] = useState<string | null>(null)
  const [graphInjectedEntity, setGraphInjectedEntity] = useState<{
    id: string
    name: string
    type: string
  } | null>(null)
  const [contextInjectedEntity, setContextInjectedEntity] = useState<{
    id: string
    name: string
    type: string
    nonce: number
  } | null>(null)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(true)
  const [graphStats, setGraphStats] = useState<LegendStats | null>(null)
  const [drawerNode, setDrawerNode] = useState<SubgraphNode | null>(null)
  // 草稿态（下拉框 / 图例 chips 编辑，确认后才生效）
  const [draftHopDepth, setDraftHopDepth] = useState(1)
  const [draftNodeTypes, setDraftNodeTypes] = useState<string[]>([])
  const [draftRelationTypes, setDraftRelationTypes] = useState<string[]>([])
  // 应用态（驱动 filterSubgraph 的生效值）
  const [hopDepth, setHopDepth] = useState(1)
  const [nodeTypes, setNodeTypes] = useState<string[]>([])
  const [relationTypes, setRelationTypes] = useState<string[]>([])

  // ── Ref to track latest workspace state for flush-on-unmount ──
  const latestWorkspaceRef = useRef({
    messages: [] as typeof messages,
    currentSubgraph: null as typeof currentSubgraph,
    riskReport: null as typeof riskReport,
    riskStages: [] as typeof riskStages,
    riskCommunity: null as typeof riskCommunity,
    riskTransmission: null as typeof riskTransmission,
    communityDiscoveryData: null as typeof communityDiscoveryData,
    activeRightPanel: 'graph' as RightPanelMode,
  })
  // Update ref on every render so the unmount flush always sees the freshest values
  latestWorkspaceRef.current = {
    messages,
    currentSubgraph,
    riskReport,
    riskStages,
    riskCommunity,
    riskTransmission,
    communityDiscoveryData,
    activeRightPanel,
  }

  // ── Flush auto-save on unmount (instead of cancelling it) ──
  // Previously the debounced save was cancelled on unmount, so navigating away
  // within 1 second of data arriving would permanently lose the workspace state.
  const autoSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    return () => {
      // On unmount: immediately flush the latest workspace state
      const ws = latestWorkspaceRef.current
      if (autoSaveTimerRef.current) {
        clearTimeout(autoSaveTimerRef.current)
        autoSaveTimerRef.current = null
      }

      const sessionId = activeSessionId || useChatStore.getState().activeSessionId
      if (!sessionId) return
      const session = useChatStore.getState().sessions.find((s) => s.id === sessionId)
      if (!session) return

      if (ws.messages.length > 0 || ws.currentSubgraph || ws.riskReport) {
        let newTitle = session.title
        if ((!newTitle || newTitle === '新会话') && ws.messages.length > 0) {
          const firstUserMsg = ws.messages.find((m) => m.role === 'user')
          if (firstUserMsg) {
            newTitle =
              firstUserMsg.content.slice(0, 20) +
              (firstUserMsg.content.length > 20 ? '...' : '')
          }
        }

        // Fire-and-forget — must not throw during React unmount
        try {
          useChatStore.getState().updateCurrentSession({
            messages: ws.messages,
            title: newTitle,
            workspaceState: {
              graphData: ws.currentSubgraph,
              riskReport: ws.riskReport,
              riskStages: ws.riskStages,
              riskCommunity: ws.riskCommunity,
              riskTransmission: ws.riskTransmission,
              communityDiscoveryData: ws.communityDiscoveryData,
              activeRightPanel: ws.activeRightPanel,
            },
          })
        } catch (e) {
          console.warn('[KnowledgeQA] unmount auto-save failed:', e)
        }
      }
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // Auto-save logic (debounced during normal operation)
  useEffect(() => {
    if (useAgentStore.getState().isLoading) return
    if (!activeSessionId) {
      if (useChatStore.getState().sessions.length === 0) {
        createNewSession()
      }
      return
    }

    const timer = setTimeout(() => {
      const activeSession = getActiveSession()
      if (!activeSession) return

      if (messages.length > 0 || currentSubgraph || riskReport) {
        let newTitle = activeSession.title
        if ((!newTitle || newTitle === '新会话') && messages.length > 0) {
          const firstUserMsg = messages.find((m) => m.role === 'user')
          if (firstUserMsg) {
            newTitle =
              firstUserMsg.content.slice(0, 20) +
              (firstUserMsg.content.length > 20 ? '...' : '')
          }
        }

        updateCurrentSession({
          messages,
          title: newTitle,
          workspaceState: {
            graphData: currentSubgraph,
            riskReport,
            riskStages,
            riskCommunity,
            riskTransmission,
            communityDiscoveryData,
            activeRightPanel,
          },
        })
      }
      autoSaveTimerRef.current = null
    }, 1000)

    autoSaveTimerRef.current = timer
    return () => {
      // NOTE: we no longer clear the timer on re-render cleanup —
      // only the unmount effect flushes it. On re-renders, the old timer
      // fires with stale values, but the guard (activeSession check)
      // prevents inconsistent writes.
      autoSaveTimerRef.current = null
      clearTimeout(timer)
    }
  }, [
    messages,
    currentSubgraph,
    riskReport,
    activeSessionId,
    updateCurrentSession,
    getActiveSession,
    createNewSession,
  ])

  // Session restoration
  useEffect(() => {
    if (useAgentStore.getState().isLoading) return
    const session = getActiveSession()
    if (!session) return

    // Migrate old 'analysis' panel setting to 'graph'; prefer saved activeRightPanel
    const savedPanel: string = session.workspaceState.activeRightPanel
      || (session.workspaceState.riskReport ? 'risk'
        : session.workspaceState.graphData ? 'graph'
        : 'graph')

    // Normalize stored graph data (handles old sessions with Neo4j-format nodes)
    const rawGraph = session.workspaceState.graphData as any
    const normalizedGraph = rawGraph ? {
      nodes: normalizeSubgraphNodes(rawGraph.nodes || []),
      edges: normalizeSubgraphEdges(rawGraph.edges || []),
      paths: rawGraph.paths || [],
    } : null

    const ws = session.workspaceState
    useAgentStore.setState({
      messages: session.messages,
      currentSubgraph: normalizedGraph as typeof rawGraph,
      riskReport: ws.riskReport || null,
      riskStages: ws.riskStages || [],
      riskCommunity: ws.riskCommunity || null,
      riskTransmission: ws.riskTransmission || null,
      communityDiscoveryData: ws.communityDiscoveryData || null,
      activeRightPanel: (ws.activeRightPanel || (savedPanel === 'analysis' ? 'graph' : savedPanel)) as 'graph' | 'risk' | 'compliance' | 'transmission',
    })

    if (normalizedGraph && graphRef.current) {
      const centerIds = (normalizedGraph.nodes || [])
        .filter((n: any) => n.meta?.isCenter)
        .map((n: any) => String(n.id))
      const neighborIds = centerIds.length > 0
        ? findNeighborIds(centerIds, normalizedGraph.edges || [])
        : []
      graphRef.current.refresh(normalizedGraph, [], centerIds.length > 0 ? centerIds : undefined, neighborIds.length > 0 ? neighborIds : undefined)
      if (centerIds.length > 0) {
        setTimeout(() => {
          graphRef.current?.focusNode(centerIds[0])
          graphRef.current?.dimNonFocused(centerIds, neighborIds)
        }, 600)
      } else {
        setTimeout(() => graphRef.current?.fitView(), 300)
      }
    }
  }, [activeSessionId])

  const graphLastUserQuery = useMemo(() => {
    const lastUserMsg = [...messages].reverse().find((m) => m.role === 'user')
    return lastUserMsg?.content || ''
  }, [messages])
  const graphSubjectIds = useMemo(
    () => currentSubgraph
      ? extractSubjectEntityIds(graphLastUserQuery, currentSubgraph.nodes)
      : [],
    [currentSubgraph, graphLastUserQuery],
  )
  const graphNeighborIds = useMemo(
    () => currentSubgraph ? findNeighborIds(graphSubjectIds, currentSubgraph.edges) : [],
    [currentSubgraph, graphSubjectIds],
  )
  // Fallback: find center nodes by meta.isCenter when text matching fails
  const graphCenterIds = useMemo(
    () => {
      if (!currentSubgraph) return [] as string[]
      // Prefer text-matched subject IDs
      if (graphSubjectIds.length > 0) return graphSubjectIds
      // Fallback to meta.isCenter flagged nodes
      const centerNodes = currentSubgraph.nodes.filter((n: any) => n.meta?.isCenter)
      if (centerNodes.length > 0) return centerNodes.map((n: any) => String(n.id))
      return [] as string[]
    },
    [currentSubgraph, graphSubjectIds],
  )
  const graphCenterNeighborIds = useMemo(
    () => currentSubgraph ? findNeighborIds(graphCenterIds, currentSubgraph.edges) : [],
    [currentSubgraph, graphCenterIds],
  )

  // ── 证据子图三层模型：已加载图 → 可见图 → 渲染图 ──
  const filtered = useMemo(
    () => filterSubgraph(currentSubgraph, {
      roots: graphCenterIds,
      hopDepth,
      nodeTypes,
      relationTypes,
      revealedIds: revealedNodeIds,
    }),
    [currentSubgraph, graphCenterIds, hopDepth, nodeTypes, relationTypes, revealedNodeIds],
  )

  const visibleSubgraph: Subgraph | null = useMemo(() => {
    if (!currentSubgraph) return null
    return { nodes: filtered.nodes, edges: filtered.edges, paths: filtered.paths }
  }, [currentSubgraph, filtered])

  const nodeTypeOptions = useMemo(() => {
    const types = new Set<string>()
    for (const n of currentSubgraph?.nodes || []) {
      if (n.type) types.add(n.type)
    }
    return Array.from(types).sort().map((t) => ({ value: t, label: NODE_TYPE_LABELS[t] || t }))
  }, [currentSubgraph])

  const relationTypeOptions = useMemo(() => {
    const rels = new Set<string>()
    for (const e of currentSubgraph?.edges || []) {
      const r = e.relation || (e as any).label || (e as any).type
      if (r) rels.add(r)
    }
    return Array.from(rels).sort().map((r) => ({ value: r, label: resolveRelationLabel(r) }))
  }, [currentSubgraph])

  // ── 筛选：草稿（编辑） → 应用（确认筛选生效）──
  const applyFilters = useCallback(() => {
    setHopDepth(draftHopDepth)
    setNodeTypes(draftNodeTypes)
    setRelationTypes(draftRelationTypes)
  }, [draftHopDepth, draftNodeTypes, draftRelationTypes])

  const resetFilters = useCallback(() => {
    setDraftHopDepth(1)
    setDraftNodeTypes([])
    setDraftRelationTypes([])
    setHopDepth(1)
    setNodeTypes([])
    setRelationTypes([])
  }, [])

  const hasPendingFilterChanges = useMemo(() => {
    const setEq = (a: string[], b: string[]) =>
      JSON.stringify([...a].sort()) === JSON.stringify([...b].sort())
    return (
      draftHopDepth !== hopDepth ||
      !setEq(draftNodeTypes, nodeTypes) ||
      !setEq(draftRelationTypes, relationTypes)
    )
  }, [draftHopDepth, draftNodeTypes, draftRelationTypes, hopDepth, nodeTypes, relationTypes])

  const hasActiveFilter =
    hopDepth !== 1 || nodeTypes.length > 0 || relationTypes.length > 0 ||
    draftHopDepth !== 1 || draftNodeTypes.length > 0 || draftRelationTypes.length > 0

  // ── 完整证据子图统计（当前已加载图，非可见图）──
  const fullGraphStats = useMemo<LegendStats | null>(() => {
    if (!currentSubgraph) return null
    const nodeCounts: Record<string, number> = {}
    const edgeCounts: Record<string, number> = {}
    for (const n of currentSubgraph.nodes) {
      const t = n.type || 'Unknown'
      nodeCounts[t] = (nodeCounts[t] || 0) + 1
    }
    for (const e of currentSubgraph.edges) {
      const r = resolveEdgeRelation(e) || 'UNKNOWN'
      edgeCounts[r] = (edgeCounts[r] || 0) + 1
    }
    return {
      totalNodes: currentSubgraph.nodes.length,
      totalEdges: currentSubgraph.edges.length,
      nodeCounts,
      edgeCounts,
    }
  }, [currentSubgraph])

  // ── 开发模式：三层数据流日志 + 统计一致性断言（不一致仅 warn）──
  useEffect(() => {
    if (process.env.NODE_ENV === 'production') return
    console.log(
      `[EvidenceGraph] loaded=${currentSubgraph?.nodes.length ?? 0} nodes / ${currentSubgraph?.edges.length ?? 0} edges · ` +
      `visible=${visibleSubgraph?.nodes.length ?? 0} nodes / ${visibleSubgraph?.edges.length ?? 0} edges · hop=${hopDepth}`,
    )
    if (subgraphStats && currentSubgraph) {
      if (
        subgraphStats.nodeCount !== currentSubgraph.nodes.length ||
        subgraphStats.edgeCount !== currentSubgraph.edges.length
      ) {
        console.warn(
          '[EvidenceGraph] stats mismatch:',
          { stats: subgraphStats, loadedNodes: currentSubgraph.nodes.length, loadedEdges: currentSubgraph.edges.length },
        )
      }
    }
  }, [currentSubgraph, visibleSubgraph, hopDepth, subgraphStats])

  // 新一问：重置筛选条件（草稿 + 应用）
  useEffect(() => {
    setDraftHopDepth(1)
    setDraftNodeTypes([])
    setDraftRelationTypes([])
    setHopDepth(1)
    setNodeTypes([])
    setRelationTypes([])
  }, [roundId])

  // Update graph when the visible subgraph changes (Loaded → Visible → Render)
  useEffect(() => {
    if (!graphRef.current) return undefined

    if (!visibleSubgraph) {
      graphRef.current.clear()
      setGraphStats(null)
      return undefined
    }

    const doRefresh = () => {
      if (!graphRef.current) return false

      graphRef.current.refresh(visibleSubgraph, alignmentFeatures, graphCenterIds, graphCenterNeighborIds)
      setTimeout(() => graphRef.current?.fitView(), 300)
      return true
    }

    if (!doRefresh()) {
      // Graph not ready yet — retry once after a short delay
      console.log('[KnowledgeQA] graphRef not ready, retrying refresh in 100ms...')
      const retryTimer = setTimeout(() => {
        if (!doRefresh()) {
          console.warn('[KnowledgeQA] graphRef still not ready after retry — subgraph data may not be rendered')
        }
      }, 100)
      return () => clearTimeout(retryTimer)
    }
    return undefined
  }, [visibleSubgraph, alignmentFeatures, graphCenterIds, graphCenterNeighborIds])

  const handleEntityHover = useCallback((entityId: string | null) => {
    setHighlightedEntity(entityId)
    if (entityId && graphRef.current) {
      graphRef.current.focusNode(entityId)
    } else if (!entityId && graphRef.current) {
      graphRef.current.resetHighlight()
    }
  }, [])

  const handleNodeDoubleClick = useCallback(
    (nodeId: string, nodeName: string, nodeType: string) => {
      // 双击 = 后端 1 跳展开（POST /api/v1/graph/expand/{node_id}）
      useAgentStore.getState().expandSubgraphNode(nodeId)
      setGraphInjectedEntity({ id: nodeId, name: nodeName, type: nodeType })
    },
    []
  )

  const focusOrExpandEntity = useCallback((entityId: string) => {
    useAgentStore.setState({ activeRightPanel: 'graph' })
    if (!graphRef.current) return
    const exists = useAgentStore.getState().currentSubgraph?.nodes.some((n) => String(n.id) === entityId)
    if (exists) {
      graphRef.current.focusNode(entityId)
    } else {
      useAgentStore.getState().expandSubgraphNode(entityId)
    }
  }, [])

  const handleEntityClick = useCallback((entityId: string, _entityType: string) => {
    focusOrExpandEntity(entityId)
  }, [focusOrExpandEntity])

  const handleJumpToGraph = useCallback(
    (entityId: string, _entityName: string, _entityType: string) => {
      focusOrExpandEntity(entityId)
    },
    [focusOrExpandEntity]
  )

  const handleAddRiskSubjectToContext = useCallback(
    (entityId: string, entityName: string, entityType: string) => {
      setContextInjectedEntity({
        id: entityId || entityName,
        name: entityName || entityId,
        type: entityType || 'COMPANY',
        nonce: Date.now(),
      })
    },
    []
  )

  // ── Graph stats & node click handlers ──
  const handleNodeClick = useCallback((node: SubgraphNode) => {
    setDrawerNode(node)
  }, [])

  const handleCanvasClick = useCallback(() => {
    setDrawerNode(null)
    setDraftHopDepth(1)
    setDraftNodeTypes([])
    setDraftRelationTypes([])
    setHopDepth(1)
    setNodeTypes([])
    setRelationTypes([])
  }, [])

  const handleDrawerClose = useCallback(() => {
    setDrawerNode(null)
    graphRef.current?.translateCanvas(0, 0)
  }, [])

  const handleDrawerJumpToNode = useCallback((nodeId: string, nodeName: string) => {
    const subgraph = useAgentStore.getState().currentSubgraph
    const targetNode = subgraph?.nodes.find((n) => String(n.id) === nodeId)
    if (targetNode) {
      setDrawerNode(targetNode)
      graphRef.current?.focusNode(nodeId)
    }
  }, [])

  const toggleNodeType = useCallback((type: string) => {
    setDraftNodeTypes((prev) => {
      const all = nodeTypeOptions.map((o) => o.value)
      if (prev.length === 0) return all.filter((t) => t !== type)
      if (prev.includes(type)) return prev.filter((t) => t !== type)
      return [...prev, type]
    })
  }, [nodeTypeOptions])

  const toggleRelationType = useCallback((rel: string) => {
    setDraftRelationTypes((prev) => {
      const all = relationTypeOptions.map((o) => o.value)
      if (prev.length === 0) return all.filter((r) => r !== rel)
      if (prev.includes(rel)) return prev.filter((r) => r !== rel)
      return [...prev, rel]
    })
  }, [relationTypeOptions])

  const handleNodeExpand = useCallback((nodeId: string) => {
    expandSubgraphNode(nodeId)
  }, [expandSubgraphNode])

  const handleLegendHighlight = useCallback((cat: string | null) => {
    graphRef.current?.applyHighlight(cat)
  }, [])

  const lastQueryText = useMemo(() => {
    const lastUserMsg = [...messages].reverse().find((m) => m.role === 'user')
    return lastUserMsg?.content || ''
  }, [messages])

  const handleBFFSend = useCallback(
    async (query: string) => {
      // XXX: /api/rewrite 暂未实现，直接调用统一链路
      // IntentAgent + Entity Resolution 在后端内部处理 query rewrite
      await sendUnifiedMessage(query)
    },
    [sendUnifiedMessage]
  )

  // REMOVED: auto-trigger of independent REST calls for community discovery and risk paths.
  // These are now delivered via SSE through the unified pipeline:
  //   - CommunityDiscoveryPanel uses onExpandedCommunity → communityDiscoveryData
  //   - RiskTransmissionPanel uses onRiskPaths → riskTransmission
  // The separate REST calls caused data inconsistency with the SSE pipeline results.

  return (
    <PageContainer>
      <div
        style={{
          display: 'flex',
          height: 'calc(100vh - 64px)',
          overflow: 'hidden',
          background: DESIGN_TOKENS.BG_CANVAS,
          margin: '-72px -24px -24px',
          borderRadius: 0,
        }}
      >
        {/* Sidebar */}
        {!hideChat && (
          <ChatSidebar
            collapsed={sidebarCollapsed}
            onToggle={() => setSidebarCollapsed(!sidebarCollapsed)}
          />
        )}

        {/* Workspace */}
        <div style={{ display: 'flex', flexDirection: 'column', flex: 1, overflow: 'hidden' }}>

          {/* Main content: Left Chat + Right Panel */}
          <div
            style={{
              display: 'flex',
              flex: 1,
              overflow: 'hidden',
              padding: '16px',
              gap: '16px',
            }}
          >
            {/* Left: Chat Panel */}
            {!hideChat && (
              <div
                style={{
                  width: 'clamp(320px, 32vw, 520px)',
                  flexShrink: 0,
                  borderRadius: 20,
                  overflow: 'hidden',
                  display: 'flex',
                  flexDirection: 'column',
                  background: '#fff',
                  boxShadow: DESIGN_TOKENS.SHADOW_MD,
                  border: `1px solid ${DESIGN_TOKENS.BORDER_DEFAULT}`,
                }}
              >
              <WorkspaceContainer
                messages={messages}
                isLoading={isLoading}
                pendingRecommendations={pendingRecommendations}
                onSendMessage={handleBFFSend}
                onClearHistory={clearHistory}
                onEntityHover={handleEntityHover}
                onEntityClick={handleEntityClick}
                highlightedEntity={highlightedEntity}
                graphInjectedEntity={graphInjectedEntity}
                onClearGraphInject={() => setGraphInjectedEntity(null)}
                contextInjectedEntity={contextInjectedEntity}
              />

              {clarifyMessage && (
                <div
                  style={{
                    margin: '0 16px 16px',
                    padding: '10px 14px',
                    background: 'rgba(245,169,66,0.12)',
                    border: '1px solid rgba(245,169,66,0.3)',
                    borderRadius: 10,
                    fontSize: 13,
                    color: '#92400e',
                    lineHeight: 1.6,
                  }}
                >
                  <strong
                    style={{
                      fontSize: 12,
                      textTransform: 'uppercase',
                      letterSpacing: 0.5,
                    }}
                  >
                    Needs Clarification
                  </strong>
                  <div style={{ marginTop: 6 }}>{clarifyMessage}</div>
                </div>
              )}
              </div>
            )}

            {/* Right: Graph / Analysis Panel */}
            <div
              style={{
                flex: 1,
                borderRadius: 20,
                overflow: 'hidden',
                display: 'flex',
                flexDirection: 'column',
                background: '#fff',
                boxShadow: DESIGN_TOKENS.SHADOW_MD,
                border: `1px solid ${DESIGN_TOKENS.BORDER_DEFAULT}`,
              }}
            >
              <div
                style={{
                  padding: hideChat ? 0 : '10px 16px',
                  borderBottom: hideChat ? 'none' : '1px solid #f1f5f9',
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  background: 'rgba(255, 255, 255, 0.5)',
                  backdropFilter: 'blur(10px)',
                  flexShrink: 0,
                }}
              >
                {!hideChat && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <Segmented
                      options={[
                        { label: '证据子图', value: 'graph' },
                        { label: '群体发现', value: 'community_discovery' },
                        { label: '风险传导', value: 'transmission' },
                        { label: '治理报告', value: 'risk' },
                      ]}
                      value={activeRightPanel}
                      onChange={(val) =>
                        useAgentStore.setState({ activeRightPanel: val as RightPanelMode })
                      }
                      size="middle"
                      style={{
                        background: '#f1f5f9',
                        padding: '2px',
                        borderRadius: '10px',
                      }}
                    />
                  </div>
                )}
                {activeRightPanel === 'graph' && graphStats && (
                  <LegendPanel
                    stats={graphStats}
                    fullStats={fullGraphStats}
                    loadedNodes={currentSubgraph?.nodes?.length ?? 0}
                    loadedEdges={currentSubgraph?.edges?.length ?? 0}
                    selectedNodeTypes={draftNodeTypes}
                    selectedRelationTypes={draftRelationTypes}
                    onToggleNodeType={toggleNodeType}
                    onToggleRelationType={toggleRelationType}
                    onHighlight={handleLegendHighlight}
                    truncated={filtered.stats.truncated}
                  />
                )}
                {activeRightPanel === 'graph' && (
                  <GraphFilterBar
                    hopDepth={draftHopDepth}
                    onHopDepthChange={setDraftHopDepth}
                    nodeTypes={draftNodeTypes}
                    onNodeTypesChange={setDraftNodeTypes}
                    relationTypes={draftRelationTypes}
                    onRelationTypesChange={setDraftRelationTypes}
                    nodeTypeOptions={nodeTypeOptions}
                    relationTypeOptions={relationTypeOptions}
                    onApply={applyFilters}
                    onReset={resetFilters}
                    hasPendingChanges={hasPendingFilterChanges}
                    hasFilter={hasActiveFilter}
                    disabled={!currentSubgraph}
                  />
                )}
              </div>

              <div style={{ flex: 1, position: 'relative', overflow: 'hidden' }}>
                {/* Loading overlay */}
                {isLoading && (
                  <div style={{
                    position: 'absolute', inset: 0, zIndex: 999,
                    display: 'flex', alignItems: 'center', justifyContent: 'center',
                    background: 'rgba(255,255,255,0.75)', backdropFilter: 'blur(4px)',
                    borderRadius: 20,
                  }}>
                    <Spin size="large" tip="分析中...">
                      <div style={{ padding: 60 }} />
                    </Spin>
                  </div>
                )}
                {/* All 5 panels are always mounted; visibility + pointer-events toggle
                    preserves G6 canvas dimensions so graphs don't collapse to 0×0. */}
                <div style={{ position: 'absolute', inset: 0, zIndex: activeRightPanel === 'risk' ? 1 : 0, visibility: activeRightPanel === 'risk' ? 'visible' : 'hidden', pointerEvents: activeRightPanel === 'risk' ? 'auto' : 'none', display: 'flex', overflow: 'hidden' }}>
                  <RiskReportPanel
                    key={`risk-${roundId}`}
                    report={riskReport}
                    stages={riskStages}
                    community={riskCommunity}
                    entityCommunityMap={riskEntityCommunityMap}
                    isLoading={isLoading}
                    error={error}
                    onJumpToGraph={handleJumpToGraph}
                    onAddToContext={handleAddRiskSubjectToContext}
                    onRetry={retryRiskQuery}
                    queryText={lastQueryText}
                    currentSubgraph={currentSubgraph}
                    resolvedEntities={resolvedEntities}
                    riskScores={riskScores}
                    governancePlan={governancePlan}
                    complianceScores={complianceScores}
                    queryVersion={roundId}
                  />
                </div>
                <div style={{ position: 'absolute', inset: 0, zIndex: activeRightPanel === 'transmission' ? 1 : 0, visibility: activeRightPanel === 'transmission' ? 'visible' : 'hidden', pointerEvents: activeRightPanel === 'transmission' ? 'auto' : 'none', display: 'flex', overflow: 'hidden' }}>
                  <RiskTransmissionPanel
                    key={`transmission-${roundId}`}
                    data={riskTransmission}
                    isLoading={isLoading}
                    queryVersion={roundId}
                    seedNames={resolvedEntities
                      .filter((e) => e.canonical_name)
                      .map((e) => e.canonical_name!)
                    }
                    seedIds={resolvedEntities
                      .filter((e) => e.kg_node_id)
                      .map((e) => e.kg_node_id!)
                    }
                    onFetch={(names, ids, hop) =>
                      useAgentStore.getState().fetchRiskPathsStandalone(names, ids, hop)
                    }
                  />
                </div>
                <div style={{ position: 'absolute', inset: 0, zIndex: activeRightPanel === 'community_discovery' ? 1 : 0, visibility: activeRightPanel === 'community_discovery' ? 'visible' : 'hidden', pointerEvents: activeRightPanel === 'community_discovery' ? 'auto' : 'none', display: 'flex', overflow: 'hidden' }}>
                  <CommunityDiscoveryPanel
                    key={`community_discovery-${roundId}`}
                    data={communityDiscoveryData}
                    isLoading={communityDiscoveryLoading}
                    error={communityDiscoveryError}
                    selectedCommunityId={selectedCommunityId}
                    queryVersion={roundId}
                    onSelectCommunity={(commId) =>
                      useAgentStore.setState({ selectedCommunityId: commId })
                    }
                    onFetch={(names, ids, hop) =>
                      useAgentStore.getState().fetchCommunityDiscovery(names, ids, hop)
                    }
                    seedNames={resolvedEntities
                      .filter((e) => e.canonical_name)
                      .map((e) => e.canonical_name!)
                    }
                    seedIds={resolvedEntities
                      .filter((e) => e.kg_node_id)
                      .map((e) => e.kg_node_id!)
                    }
                  />
                </div>
                <div style={{ position: 'absolute', inset: 0, zIndex: activeRightPanel === 'community_graph' ? 1 : 0, visibility: activeRightPanel === 'community_graph' ? 'visible' : 'hidden', pointerEvents: activeRightPanel === 'community_graph' ? 'auto' : 'none', display: 'flex', overflow: 'hidden' }}>
                  <GlobalCommunityGraph
                    key={`community_graph-${roundId}`}
                    result={expandedCommunityResult}
                    expandedCommunityId={expandedCommunityId}
                    onExpandCommunity={(commId) =>
                      useAgentStore.setState({ expandedCommunityId: commId })
                    }
                  />
                </div>
                <div style={{ position: 'absolute', inset: 0, zIndex: activeRightPanel === 'graph' ? 1 : 0, visibility: activeRightPanel === 'graph' ? 'visible' : 'hidden', pointerEvents: activeRightPanel === 'graph' ? 'auto' : 'none', display: 'flex', overflow: 'hidden' }}>
                  <EnhancedGraphPanel
                    key={`graph-${roundId}`}
                    ref={graphRef}
                    subgraph={visibleSubgraph}
                    alignmentFeatures={alignmentFeatures}
                    entityCommunityMap={riskEntityCommunityMap}
                    queryVersion={roundId}
                    onNodeDoubleClick={handleNodeDoubleClick}
                    onNodeExpand={handleNodeExpand}
                    onNodeHover={(nodeId) => setHighlightedEntity(nodeId)}
                    highlightedEntity={highlightedEntity}
                    onNodeClick={handleNodeClick}
                    onCanvasClick={handleCanvasClick}
                    onStatsChange={setGraphStats}
                  />
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* ── Node Detail Drawer ── */}
      <Drawer
        title={null}
        placement="right"
        width={380}
        open={drawerNode !== null}
        onClose={handleDrawerClose}
        closable={true}
        styles={{ body: { padding: 0 }, mask: { background: 'rgba(0,0,0,0.05)' } }}
      >
        {drawerNode && (() => {
          const subgraph = useAgentStore.getState().currentSubgraph
          const nodeType = drawerNode.type || ''
          const typeColor = NODE_TYPE_COLORS[nodeType] || '#8c8c8c'
          const typeLabel = NODE_TYPE_LABELS[nodeType] || nodeType || '未知'
          const riskLevel = drawerNode.risk_level
          const rv = riskLevel ? RISK_LEVEL_VISUAL[riskLevel] : null

          // Find connected edges and neighbor nodes
          const connectedEdges = (subgraph?.edges || []).filter(
            (e) => String(e.source) === String(drawerNode.id) || String(e.target) === String(drawerNode.id)
          )
          const neighborIds = new Set<string>()
          connectedEdges.forEach((e) => {
            const src = String(e.source); const tgt = String(e.target)
            if (src !== String(drawerNode.id)) neighborIds.add(src)
            if (tgt !== String(drawerNode.id)) neighborIds.add(tgt)
          })
          const neighborNodes = (subgraph?.nodes || []).filter(
            (n) => neighborIds.has(String(n.id))
          )

          const displayName = getNodeDisplayName(drawerNode)
          const attributeRows = getNodeAttributes(drawerNode)

          return (
            <div>
              {/* Header */}
              <div style={{ padding: '20px 24px 16px', borderBottom: '1px solid #f1f5f9' }}>
                <div style={{ fontSize: 18, fontWeight: 700, color: '#0f172a', lineHeight: 1.3, marginBottom: 10 }}>
                  {displayName}
                </div>
                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                  <span style={{
                    display: 'inline-block', padding: '2px 10px', borderRadius: 6, fontSize: 12, fontWeight: 600,
                    color: typeColor, background: `${typeColor}12`, border: `1px solid ${typeColor}30`
                  }}>
                    {typeLabel}
                  </span>
                  {rv && (
                    <span style={{
                      display: 'inline-block', padding: '2px 10px', borderRadius: 6, fontSize: 12, fontWeight: 600,
                      color: rv.border, background: rv.bg, border: `1px solid ${rv.border}40`
                    }}>
                      {rv.label}
                    </span>
                  )}
                  {drawerNode.rating !== undefined && drawerNode.rating !== null && (
                    <span style={{ fontSize: 12, color: '#64748b', padding: '2px 6px' }}>
                      评分: {drawerNode.rating}
                    </span>
                  )}
                  {drawerNode.year && (
                    <span style={{ fontSize: 12, color: '#64748b', padding: '2px 6px' }}>
                      {drawerNode.year}
                    </span>
                  )}
                </div>
              </div>

              <div style={{ padding: '16px 24px' }}>
                {/* Section: Overview / Evidence */}
                {drawerNode.overview && (
                  <div style={{ marginBottom: 20 }}>
                    <div style={{ fontSize: 13, fontWeight: 700, color: '#475569', marginBottom: 8, textTransform: 'uppercase', letterSpacing: 0.5 }}>
                      溯源文本
                    </div>
                    <div style={{ fontSize: 13, color: '#334155', lineHeight: 1.7, maxHeight: 200, overflowY: 'auto', background: '#f8fafc', borderRadius: 8, padding: '10px 12px' }}>
                      {drawerNode.overview.length > 500 ? drawerNode.overview.slice(0, 500) + '...' : drawerNode.overview}
                    </div>
                  </div>
                )}

                {/* Section: Entity Attributes */}
                {attributeRows.length > 0 && (
                  <div style={{ marginBottom: 20 }}>
                    <div style={{ fontSize: 13, fontWeight: 700, color: '#475569', marginBottom: 8, textTransform: 'uppercase', letterSpacing: 0.5 }}>
                      全部属性 ({attributeRows.length})
                    </div>
                    <div style={{ display: 'grid', gap: 8 }}>
                      {attributeRows.map((attr) => (
                        <div
                          key={attr.key}
                          style={{
                            display: 'grid',
                            gridTemplateColumns: '92px minmax(0, 1fr)',
                            gap: 10,
                            alignItems: 'start',
                            padding: '8px 10px',
                            borderRadius: 8,
                            background: '#f8fafc',
                            border: '1px solid #eef2f7',
                          }}
                        >
                          <div style={{ fontSize: 12, color: '#64748b', fontWeight: 600 }}>
                            {attr.label}
                          </div>
                          <div style={{ fontSize: 12, color: '#1e293b', lineHeight: 1.6, wordBreak: 'break-word' }}>
                            {attr.value}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Section: Connected Entities */}
                {neighborNodes.length > 0 && (
                  <div>
                    <div style={{ fontSize: 13, fontWeight: 700, color: '#475569', marginBottom: 8, textTransform: 'uppercase', letterSpacing: 0.5 }}>
                      关联实体 ({neighborNodes.length})
                    </div>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                      {neighborNodes.map((neighbor) => {
                        const nId = String(neighbor.id)
                        const nType = neighbor.type || ''
                        const nColor = NODE_TYPE_COLORS[nType] || '#8c8c8c'
                        const nTypeLabel = NODE_TYPE_LABELS[nType] || nType
                        const nName = getNodeDisplayName(neighbor)
                        // Find relation type
                        const relEdge = connectedEdges.find(
                          (e) => String(e.source) === nId || String(e.target) === nId
                        )
                        const relType = relEdge?.relation || '相关'
                        const relLabel = resolveRelationLabel(relType)
                        return (
                          <div
                            key={nId}
                            onClick={() => handleDrawerJumpToNode(nId, String(nName))}
                            style={{
                              display: 'flex', alignItems: 'center', gap: 10, padding: '8px 12px',
                              borderRadius: 8, cursor: 'pointer', transition: 'background 0.15s',
                              border: '1px solid #f1f5f9',
                            }}
                            onMouseEnter={(e) => { e.currentTarget.style.background = '#f8fafc' }}
                            onMouseLeave={(e) => { e.currentTarget.style.background = 'transparent' }}
                          >
                            <span style={{
                              width: 8, height: 8, borderRadius: '50%', flexShrink: 0,
                              background: nColor,
                            }} />
                            <div style={{ flex: 1, minWidth: 0 }}>
                              <div style={{ fontSize: 13, fontWeight: 600, color: '#1e293b', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                                {String(nName).length > 18 ? String(nName).slice(0, 16) + '...' : nName}
                              </div>
                              <div style={{ fontSize: 11, color: '#94a3b8' }}>
                                {nTypeLabel} · {relLabel}
                              </div>
                            </div>
                            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="#94a3b8" strokeWidth="2">
                              <path d="M9 18l6-6-6-6" />
                            </svg>
                          </div>
                        )
                      })}
                    </div>
                  </div>
                )}

                {/* Empty state */}
                {!drawerNode.overview && attributeRows.length === 0 && neighborNodes.length === 0 && (
                  <div style={{ textAlign: 'center', padding: 40, color: '#94a3b8', fontSize: 13 }}>
                    暂无更多详情
                  </div>
                )}
              </div>
            </div>
          )
        })()}
      </Drawer>

      <style>{`
        @keyframes pulse {
          0%, 100% { opacity: 1; }
          50% { opacity: 0.5; }
        }
      `}</style>
    </PageContainer>
  )
}

export default KnowledgeQA
