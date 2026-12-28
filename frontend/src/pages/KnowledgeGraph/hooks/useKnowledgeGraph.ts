import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { expandGraphNode, searchAllGraph, subjectTraverseGraph } from '@/api/knowledgeGraph';
import type {
  ExpandNodePayload,
  KGEdge,
  KGNode,
  KGSummary,
  KGTriple,
  SearchAllPayload,
  SubjectTraversePayload,
} from '@/types/knowledgeGraph';
import {
  computeCurrentSubgraphStats,
  mergeGraph,
  normalizeEdge,
  normalizeNode,
} from '@/utils/knowledgeGraph';

const EMPTY_SUMMARY: KGSummary = { nodeCount: 0, edgeCount: 0 };

// Module-level cache to preserve graph state across page navigation
let _cachedGraphState: {
  nodes: KGNode[];
  edges: KGEdge[];
  matchedNodes: KGNode[];
  triples: KGTriple[];
  summary: KGSummary;
  warnings: string[];
  traceId: string | null;
  initialized: boolean;
} = {
  nodes: [], edges: [], matchedNodes: [], triples: [],
  summary: EMPTY_SUMMARY, warnings: [], traceId: null, initialized: false,
};

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '知识图谱请求失败';
}

export function useKnowledgeGraph(initialQuery?: string) {
  const [nodes, setNodes] = useState<KGNode[]>(_cachedGraphState.nodes);
  const [edges, setEdges] = useState<KGEdge[]>(_cachedGraphState.edges);
  const [matchedNodes, setMatchedNodes] = useState<KGNode[]>(_cachedGraphState.matchedNodes);
  const [triples, setTriples] = useState<KGTriple[]>(_cachedGraphState.triples);
  const [summary, setSummary] = useState<KGSummary>(_cachedGraphState.summary);
  const [warnings, setWarnings] = useState<string[]>(_cachedGraphState.warnings);
  const [traceId, setTraceId] = useState<string | null>(_cachedGraphState.traceId);
  const [graphError, setGraphError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [initialized, setInitialized] = useState(_cachedGraphState.initialized);
  const didInitRef = useRef(false);

  const currentStats = useMemo(
    () => computeCurrentSubgraphStats(nodes, edges),
    [nodes, edges],
  );

  const loadInitialGraph = useCallback(async () => {
    // Skip meaningless random-graph load on page mount.
    // The canvas starts empty; user triggers search/expand explicitly.
    setLoading(false);
    setInitialized(true);
  }, []);

  const search = useCallback(async (payload: SearchAllPayload) => {
    setLoading(true);
    setGraphError(null);
    try {
      const response = await searchAllGraph(payload);
      const matchedIds = new Set(
        (response.matchedNodes || []).map(node => String(node.id ?? node.element_id)),
      );
      const normalizedNodes = (response.nodes || []).map((raw) => ({
        ...normalizeNode(raw),
        isMatched: matchedIds.has(String(raw.id ?? raw.element_id)),
        isCenter: matchedIds.has(String(raw.id ?? raw.element_id)),
      }));
      const normalizedEdges = (response.edges || []).map(normalizeEdge);
      const merged = mergeGraph([], [], normalizedNodes, normalizedEdges);
      const normalizedMatched = (response.matchedNodes || []).map((raw) => ({
        ...normalizeNode(raw),
        isMatched: true,
        isCenter: true,
      }));

      setNodes(merged.nodes);
      setEdges(merged.edges);
      setMatchedNodes(normalizedMatched);
      setTriples(response.triples || []);
      setSummary({
        ...response.summary,
        nodeCount: merged.nodes.length,
        edgeCount: merged.edges.length,
      });
      const countWarnings = [...(response.warnings || [])];
      if (
        typeof response.summary?.edgeCount === 'number'
        && response.summary.edgeCount !== merged.edges.length
      ) {
        countWarnings.push(
          `SUMMARY_EDGE_COUNT_MISMATCH: summary=${response.summary.edgeCount}, edges=${merged.edges.length}`,
        );
      }
      setWarnings(countWarnings);
      setTraceId(response.traceId || null);
      return response;
    } catch (error) {
      setGraphError(errorMessage(error));
      throw error;
    } finally {
      setLoading(false);
    }
  }, []);

  const subjectTraverse = useCallback(async (payload: SubjectTraversePayload) => {
    setLoading(true);
    setGraphError(null);
    try {
      const response = await subjectTraverseGraph(payload);
      const matchedIds = new Set(
        (response.matchedNodes || []).map(node => String(node.id ?? node.element_id)),
      );
      const normalizedNodes = (response.nodes || []).map((raw) => ({
        ...normalizeNode(raw),
        isMatched: matchedIds.has(String(raw.id ?? raw.element_id)),
        isCenter: matchedIds.has(String(raw.id ?? raw.element_id)),
      }));
      const normalizedEdges = (response.edges || []).map(normalizeEdge);
      const merged = mergeGraph([], [], normalizedNodes, normalizedEdges);
      const normalizedMatched = (response.matchedNodes || []).map((raw) => ({
        ...normalizeNode(raw),
        isMatched: true,
        isCenter: true,
      }));

      setNodes(merged.nodes);
      setEdges(merged.edges);
      setMatchedNodes(normalizedMatched);
      setTriples(response.triples || []);
      setSummary({
        ...response.summary,
        nodeCount: merged.nodes.length,
        edgeCount: merged.edges.length,
      });
      setWarnings([...(response.warnings || [])]);
      setTraceId(response.traceId || null);
      return response;
    } catch (error) {
      setGraphError(errorMessage(error));
      throw error;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (didInitRef.current) return;
    didInitRef.current = true;
    if (initialQuery && initialQuery.trim()) {
      void search({
        query: initialQuery.trim(),
        layer: 'all',
        depth: 2,
        limit: 1000,
        nodeLimit: 1000,
        layerWhitelist: ['Subject', 'Event', 'Feature', 'Regulation'],
        relationWhitelist: [],
        includeProperties: true,
        outputFormat: 'subgraph',
        deduplicate: true,
        responseMode: 'full',
        traversalMode: 'cascade',
      }).catch(() => {
        // Graph error is handled by the hook itself.
      }).finally(() => {
        setInitialized(true);
      });
    } else {
      void loadInitialGraph();
    }
  }, []);

  const expand = useCallback(async (
    nodeId: string,
    payload: ExpandNodePayload = {},
  ) => {
    setLoading(true);
    setGraphError(null);
    try {
      const response = await expandGraphNode(nodeId, payload);
      const normalizedNodes = (response.nodes || []).map((raw) => ({
        ...normalizeNode(raw),
        isCenter: String(raw.id ?? raw.element_id) === nodeId,
      }));
      const normalizedEdges = (response.edges || []).map(normalizeEdge);

      const clearedCenters = nodes.map(node => ({ ...node, isCenter: false }));
      const merged = mergeGraph(clearedCenters, edges, normalizedNodes, normalizedEdges);
      setNodes(merged.nodes);
      setEdges(merged.edges);
      setSummary({
        ...response.summary,
        centerNodeId: nodeId,
        nodeCount: merged.nodes.length,
        edgeCount: merged.edges.length,
      });
      const countWarnings = [...(response.warnings || [])];
      if (
        typeof response.summary?.edgeCount === 'number'
        && response.summary.edgeCount !== merged.edges.length
      ) {
        countWarnings.push(
          `SUMMARY_EDGE_COUNT_MISMATCH: summary=${response.summary.edgeCount}, edges=${merged.edges.length}`,
        );
      }
      setWarnings(countWarnings);
      setTraceId(response.traceId || null);
      return response;
    } catch (error) {
      setGraphError(errorMessage(error));
      throw error;
    } finally {
      setLoading(false);
    }
  }, [nodes, edges]);

  const clear = useCallback(() => {
    setNodes([]);
    setEdges([]);
    setMatchedNodes([]);
    setTriples([]);
    setSummary(EMPTY_SUMMARY);
    setWarnings([]);
    setTraceId(null);
    setGraphError(null);
  }, []);

  // Sync graph state to module-level cache on change (preserves across page navigation)
  useEffect(() => {
    _cachedGraphState = { nodes, edges, matchedNodes, triples, summary, warnings, traceId, initialized };
  }, [nodes, edges, matchedNodes, triples, summary, warnings, traceId, initialized]);

  return {
    nodes,
    edges,
    matchedNodes,
    triples,
    summary,
    warnings,
    traceId,
    graphError,
    loading,
    initialized,
    currentStats,
    setGraphError,
    loadInitialGraph,
    search,
    subjectTraverse,
    expand,
    clear,
  };
}
