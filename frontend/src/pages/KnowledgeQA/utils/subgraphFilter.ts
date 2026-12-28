import type { Subgraph, SubgraphNode, SubgraphEdge } from '../types/api'

/** 展示条件过滤（Page State）。空数组 = 不限制。 */
export interface GraphViewFilter {
  hopDepth: number
  nodeTypes: string[]
  relationTypes: string[]
}

/** 展开状态（Store）。 */
export interface GraphExpansionState {
  expandedNodeIds: string[] // 已请求过后端，避免重复请求
  expandingNodeIds: string[] // 请求中，用于 loading 态
  revealedNodeIds: string[] // 本次展开新增节点，可临时突破 hop 限制
}

export interface FilterResult {
  nodes: SubgraphNode[]
  edges: SubgraphEdge[]
  paths: Subgraph['paths']
  stats: {
    loadedNodes: number
    loadedEdges: number
    visibleNodes: number
    visibleEdges: number
    truncated: boolean
  }
}

export const MAX_VISIBLE_NODES = 300
export const MAX_VISIBLE_EDGES = 800

/** 从边中解析原始关系码（兼容 relation / label / type 字段）。 */
export function resolveEdgeRelation(edge: SubgraphEdge): string {
  return edge.relation || (edge as any).label || (edge as any).type || 'RELATED'
}

/** 从主体出发的**无向多源 BFS**，返回可达节点的跳数（主体=0）。不可达节点不包含在内。 */
export function computeHopDistance(
  nodes: SubgraphNode[],
  edges: SubgraphEdge[],
  rootIds: string[],
): Map<string, number> {
  const adj = new Map<string, Set<string>>()
  for (const n of nodes) adj.set(String(n.id), new Set())
  for (const e of edges) {
    const s = String(e.source)
    const t = String(e.target)
    adj.get(s)?.add(t)
    adj.get(t)?.add(s)
  }

  const dist = new Map<string, number>()
  const queue: string[] = []
  for (const id of rootIds) {
    const key = String(id)
    if (!dist.has(key)) {
      dist.set(key, 0)
      queue.push(key)
    }
  }

  let head = 0
  while (head < queue.length) {
    const cur = queue[head++]
    const d = dist.get(cur) ?? 0
    for (const nb of adj.get(cur) || []) {
      if (!dist.has(nb)) {
        dist.set(nb, d + 1)
        queue.push(nb)
      }
    }
  }
  return dist
}

/**
 * 由「已加载图」计算「可见图」。
 * 规则（顺序敏感）：
 *   1. 跳数过滤：roots / hop <= hopDepth / revealedIds 任一满足即可。
 *   2. 节点类型过滤：nodeTypes 为空或包含 node.type。
 *   3. 主体根节点强制保留（避免失去中心）。
 *   4. 关系过滤在节点过滤之后：两端可见且 relation 匹配；关系筛选激活时，无匹配关系的非主体节点隐藏。
 *   5. 超出 MAX_VISIBLE_NODES/EDGES 按优先级截断。
 */
export function filterSubgraph(
  subgraph: Subgraph | null,
  filter: GraphViewFilter & { roots: string[]; revealedIds: string[] },
): FilterResult {
  const nodes = subgraph?.nodes || []
  const edges = subgraph?.edges || []
  const paths = subgraph?.paths || []

  const empty = {
    nodes: [] as SubgraphNode[],
    edges: [] as SubgraphEdge[],
    paths,
    stats: { loadedNodes: 0, loadedEdges: 0, visibleNodes: 0, visibleEdges: 0, truncated: false },
  }
  if (nodes.length === 0) return empty

  const rootSet = new Set(filter.roots.map(String))
  const revealedSet = new Set(filter.revealedIds.map(String))
  const hasRoots = rootSet.size > 0
  const distance = hasRoots ? computeHopDistance(nodes, edges, filter.roots) : new Map<string, number>()

  // 截断优先级所需：degree、路径节点
  const degree = new Map<string, number>()
  for (const e of edges) {
    const s = String(e.source)
    const t = String(e.target)
    degree.set(s, (degree.get(s) || 0) + 1)
    degree.set(t, (degree.get(t) || 0) + 1)
  }
  const pathNodeIds = new Set<string>()
  for (const p of paths) for (const nid of p.nodeIds || []) pathNodeIds.add(String(nid))

  const priorityOf = (node: SubgraphNode): number => {
    const id = String(node.id)
    if (rootSet.has(id)) return 0 // 主体
    if (pathNodeIds.has(id)) return 1 // 路径节点
    if (node.risk_level === 'high' || node.risk_level === 'medium') return 2 // 风险节点
    if (revealedSet.has(id)) return 3 // 已展开节点
    return 4 // 普通邻居
  }

  const visibleNodes: SubgraphNode[] = []
  for (const node of nodes) {
    const id = String(node.id)
    const hopVisible =
      !hasRoots ||
      rootSet.has(id) ||
      (distance.get(id) ?? Infinity) <= filter.hopDepth ||
      revealedSet.has(id)
    if (!hopVisible) continue
    if (filter.nodeTypes.length > 0 && !filter.nodeTypes.includes(node.type)) continue
    visibleNodes.push(node)
  }

  // 主体根节点强制保留（即使被类型/搜索过滤掉）
  const visibleSet = new Set(visibleNodes.map((n) => String(n.id)))
  for (const r of rootSet) {
    if (!visibleSet.has(r)) {
      const rootNode = nodes.find((n) => String(n.id) === r)
      if (rootNode) {
        visibleNodes.push(rootNode)
        visibleSet.add(r)
      }
    }
  }

  // 关系过滤：先算「匹配边」，再据此隐藏无匹配关系的节点（除主体外）
  const visibleIdSet = new Set(visibleNodes.map((n) => String(n.id)))
  const matchedEdges = edges.filter((e) => {
    if (!visibleIdSet.has(String(e.source)) || !visibleIdSet.has(String(e.target))) return false
    if (filter.relationTypes.length > 0 && !filter.relationTypes.includes(resolveEdgeRelation(e))) return false
    return true
  })

  let relationFilteredNodes = visibleNodes
  if (filter.relationTypes.length > 0) {
    const connectedIds = new Set<string>()
    for (const e of matchedEdges) {
      connectedIds.add(String(e.source))
      connectedIds.add(String(e.target))
    }
    relationFilteredNodes = visibleNodes.filter((n) => {
      const id = String(n.id)
      return rootSet.has(id) || connectedIds.has(id)
    })
  }

  let truncated = false
  let finalNodes = relationFilteredNodes
  if (relationFilteredNodes.length > MAX_VISIBLE_NODES) {
    truncated = true
    finalNodes = [...relationFilteredNodes]
      .sort((a, b) => {
        const pa = priorityOf(a)
        const pb = priorityOf(b)
        if (pa !== pb) return pa - pb
        return (degree.get(String(b.id)) || 0) - (degree.get(String(a.id)) || 0)
      })
      .slice(0, MAX_VISIBLE_NODES)
  }
  const finalIdSet = new Set(finalNodes.map((n) => String(n.id)))

  let finalEdges = matchedEdges.filter((e) =>
    finalIdSet.has(String(e.source)) && finalIdSet.has(String(e.target))
  )
  if (finalEdges.length > MAX_VISIBLE_EDGES) {
    truncated = true
    finalEdges = finalEdges.slice(0, MAX_VISIBLE_EDGES)
  }

  return {
    nodes: finalNodes,
    edges: finalEdges,
    paths,
    stats: {
      loadedNodes: nodes.length,
      loadedEdges: edges.length,
      visibleNodes: finalNodes.length,
      visibleEdges: finalEdges.length,
      truncated,
    },
  }
}
