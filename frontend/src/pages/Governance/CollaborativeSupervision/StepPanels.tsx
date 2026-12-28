import { Empty } from 'antd';
import React, { useMemo, useState } from 'react';
import { governanceListApi } from '@/api/governanceList';
import CommunityDiscoveryPanel from '@/pages/KnowledgeQA/components/CommunityDiscoveryPanel';
import { EnhancedGraphPanel } from '@/pages/KnowledgeQA/components/EnhancedGraphPanel';
import GraphFilterBar from '@/pages/KnowledgeQA/components/GraphFilterBar';
import LegendPanel, { type LegendStats } from '@/pages/KnowledgeQA/components/LegendPanel';
import RiskReportPanel from '@/pages/KnowledgeQA/components/RiskReportPanel';
import RiskTransmissionPanel from '@/pages/KnowledgeQA/components/RiskTransmissionPanel';
import { NODE_TYPE_LABELS, resolveRelationLabel } from '@/pages/KnowledgeQA/components/graphStyles';
import { useAgentStore } from '@/pages/KnowledgeQA/store/agentStore';
import { filterSubgraph, resolveEdgeRelation } from '@/pages/KnowledgeQA/utils/subgraphFilter';
import type { RiskReport } from '@/pages/KnowledgeQA/types/api';
import { useGovernanceStepStore } from './governanceStepStore';

const PANEL_WRAPPER: React.CSSProperties = {
  height: 620,
  border: '1px solid #f0f0f0',
  borderRadius: 8,
  overflow: 'auto',
  background: '#fff',
  padding: 16,
};

/**
 * 分步结果面板（独立于 KnowledgeQA 会话机制，数据直接来自 agentStore）：
 * - 证据子图：Step1 写入 currentSubgraph
 * - 群体发现：Step2 写入 communityDiscoveryData
 * - 风险传导：Step3 写入 riskTransmission
 * - 治理报告：Step4 写入 riskReport
 */

export const SubgraphPanel: React.FC = () => {
  const currentSubgraph = useAgentStore((s) => s.currentSubgraph);
  // 筛选状态（草稿 → 应用）
  const [hopDepth, setHopDepth] = useState(1);
  const [nodeTypes, setNodeTypes] = useState<string[]>([]);
  const [relationTypes, setRelationTypes] = useState<string[]>([]);
  const [draftHopDepth, setDraftHopDepth] = useState(1);
  const [draftNodeTypes, setDraftNodeTypes] = useState<string[]>([]);
  const [draftRelationTypes, setDraftRelationTypes] = useState<string[]>([]);

  const nodeTypeOptions = useMemo(() => {
    const types = new Set<string>();
    for (const n of currentSubgraph?.nodes || []) {
      if (n.type) types.add(n.type);
    }
    return Array.from(types).sort().map((t) => ({ value: t, label: NODE_TYPE_LABELS[t] || t }));
  }, [currentSubgraph]);

  const relationTypeOptions = useMemo(() => {
    const rels = new Set<string>();
    for (const e of currentSubgraph?.edges || []) {
      const r = resolveEdgeRelation(e);
      if (r) rels.add(r);
    }
    return Array.from(rels).sort().map((r) => ({ value: r, label: resolveRelationLabel(r) }));
  }, [currentSubgraph]);

  const filtered = useMemo(
    () =>
      filterSubgraph(currentSubgraph, {
        roots: [],
        hopDepth,
        nodeTypes,
        relationTypes,
        revealedIds: [],
      }),
    [currentSubgraph, hopDepth, nodeTypes, relationTypes],
  );

  const visibleSubgraph = useMemo(
    () =>
      currentSubgraph
        ? { nodes: filtered.nodes, edges: filtered.edges, paths: filtered.paths }
        : null,
    [currentSubgraph, filtered],
  );

  const fullStats = useMemo<LegendStats | null>(() => {
    if (!currentSubgraph) return null;
    const nodeCounts: Record<string, number> = {};
    const edgeCounts: Record<string, number> = {};
    for (const n of currentSubgraph.nodes) {
      const t = n.type || 'Unknown';
      nodeCounts[t] = (nodeCounts[t] || 0) + 1;
    }
    for (const e of currentSubgraph.edges) {
      const r = resolveEdgeRelation(e) || 'UNKNOWN';
      edgeCounts[r] = (edgeCounts[r] || 0) + 1;
    }
    return {
      totalNodes: currentSubgraph.nodes.length,
      totalEdges: currentSubgraph.edges.length,
      nodeCounts,
      edgeCounts,
    };
  }, [currentSubgraph]);

  const visibleStats = useMemo<LegendStats | null>(() => {
    if (!visibleSubgraph) return null;
    const nodeCounts: Record<string, number> = {};
    const edgeCounts: Record<string, number> = {};
    for (const n of visibleSubgraph.nodes) {
      const t = n.type || 'Unknown';
      nodeCounts[t] = (nodeCounts[t] || 0) + 1;
    }
    for (const e of visibleSubgraph.edges) {
      const r = resolveEdgeRelation(e) || 'UNKNOWN';
      edgeCounts[r] = (edgeCounts[r] || 0) + 1;
    }
    return {
      totalNodes: visibleSubgraph.nodes.length,
      totalEdges: visibleSubgraph.edges.length,
      nodeCounts,
      edgeCounts,
    };
  }, [visibleSubgraph]);

  const hasPendingChanges = useMemo(() => {
    const eq = (a: string[], b: string[]) =>
      JSON.stringify([...a].sort()) === JSON.stringify([...b].sort());
    return (
      draftHopDepth !== hopDepth ||
      !eq(draftNodeTypes, nodeTypes) ||
      !eq(draftRelationTypes, relationTypes)
    );
  }, [draftHopDepth, draftNodeTypes, draftRelationTypes, hopDepth, nodeTypes, relationTypes]);

  const hasFilter =
    hopDepth !== 1 || nodeTypes.length > 0 || relationTypes.length > 0;

  return (
    <div
      style={{
        height: 640,
        border: '1px solid #f0f0f0',
        borderRadius: 8,
        overflow: 'hidden',
        background: '#fff',
        display: 'flex',
        flexDirection: 'column',
      }}
    >
      <div
        style={{
          padding: '10px 16px',
          borderBottom: '1px solid #f1f5f9',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          gap: 4,
          flexShrink: 0,
        }}
      >
        {fullStats ? (
          <LegendPanel
            stats={visibleStats}
            fullStats={fullStats}
            loadedNodes={currentSubgraph?.nodes?.length ?? 0}
            loadedEdges={currentSubgraph?.edges?.length ?? 0}
            selectedNodeTypes={nodeTypes}
            selectedRelationTypes={relationTypes}
            onToggleNodeType={(t) =>
              setDraftNodeTypes((prev) =>
                prev.length === 0
                  ? nodeTypeOptions.map((o) => o.value).filter((v) => v !== t)
                  : prev.includes(t)
                    ? prev.filter((v) => v !== t)
                    : [...prev, t],
              )
            }
            onToggleRelationType={(r) =>
              setDraftRelationTypes((prev) =>
                prev.length === 0
                  ? relationTypeOptions.map((o) => o.value).filter((v) => v !== r)
                  : prev.includes(r)
                    ? prev.filter((v) => v !== r)
                    : [...prev, r],
              )
            }
            onHighlight={() => {}}
            truncated={filtered.stats.truncated}
          />
        ) : null}
        <GraphFilterBar
          hopDepth={draftHopDepth}
          onHopDepthChange={setDraftHopDepth}
          nodeTypes={draftNodeTypes}
          onNodeTypesChange={setDraftNodeTypes}
          relationTypes={draftRelationTypes}
          onRelationTypesChange={setDraftRelationTypes}
          nodeTypeOptions={nodeTypeOptions}
          relationTypeOptions={relationTypeOptions}
          onApply={() => {
            setHopDepth(draftHopDepth);
            setNodeTypes(draftNodeTypes);
            setRelationTypes(draftRelationTypes);
          }}
          onReset={() => {
            setDraftHopDepth(1);
            setDraftNodeTypes([]);
            setDraftRelationTypes([]);
            setHopDepth(1);
            setNodeTypes([]);
            setRelationTypes([]);
          }}
          hasPendingChanges={hasPendingChanges}
          hasFilter={hasFilter}
          disabled={!currentSubgraph}
        />
      </div>
      <div style={{ flex: 1, overflow: 'hidden' }}>
        <EnhancedGraphPanel subgraph={visibleSubgraph} alignmentFeatures={[]} />
      </div>
    </div>
  );
};

export const CommunityPanel: React.FC = () => {
  const data = useAgentStore((s) => s.communityDiscoveryData);
  const isLoading = useAgentStore((s) => s.communityDiscoveryLoading);
  const error = useAgentStore((s) => s.communityDiscoveryError);
  const selectedCommunityId = useAgentStore((s) => s.selectedCommunityId);
  const seedNames = useGovernanceStepStore((s) => s.selectedSubjectNames);
  const seedIds = useGovernanceStepStore((s) => s.selectedSubjectIds);
  return (
    // 固定高度容器：保证内部画布（成员图谱 / 群体间关系）与证据子图同款渲染
    <div style={{ ...PANEL_WRAPPER, padding: 0, overflow: 'hidden' }}>
      <CommunityDiscoveryPanel
        data={data}
        isLoading={isLoading}
        error={error}
        selectedCommunityId={selectedCommunityId ?? null}
        onSelectCommunity={(id) => useAgentStore.setState({ selectedCommunityId: id })}
        onFetch={(names, ids, hop) =>
          useAgentStore.getState().fetchCommunityDiscovery(names, ids, hop ?? 3)
        }
        seedNames={seedNames}
        seedIds={seedIds}
      />
    </div>
  );
};

export const TransmissionPanel: React.FC = () => {
  const data = useAgentStore((s) => s.riskTransmission);
  const seedNames = useGovernanceStepStore((s) => s.selectedSubjectNames);
  const seedIds = useGovernanceStepStore((s) => s.selectedSubjectIds);
  return (
    <RiskTransmissionPanel
      data={data}
      isLoading={false}
      seedNames={seedNames}
      seedIds={seedIds}
      onFetch={(names, ids, hop) =>
        useAgentStore.getState().fetchRiskPathsStandalone(names, ids, hop ?? 3)
      }
    />
  );
};

export const ReportPanel: React.FC = () => {
  const report = useAgentStore((s) => s.riskReport) as any;
  const subgraph = useAgentStore((s) => s.currentSubgraph);
  const lastAnalysisId = useGovernanceStepStore((s) => s.analysisId);

  if (!report) {
    return (
      <div style={PANEL_WRAPPER}>
        <Empty description="尚未生成治理报告，请先执行「治理报告」步骤" style={{ marginTop: 120 }} />
      </div>
    );
  }

  /**
   * 从风险路径聚合每个主体的风险等级/分数，写入监管名单（identity_key 幂等）。
   * 等级映射：high→3、medium→2、low→1（与后端 blacklist risk_level 一致）。
   */
  const addEntitiesToBlacklist = async (
    entities: Array<{ id?: string; name: string; type: string }>,
  ): Promise<number> => {
    const levelRank: Record<string, number> = { high: 3, medium: 2, low: 1 };
    const scores = new Map<
      string,
      { level: string; score: number; description: string; pathIds: string[]; types: Set<string> }
    >();
    for (const p of Array.isArray(report.risk_paths) ? report.risk_paths : []) {
      const lvl = String(p?.risk_level || p?.riskLevel || 'medium').toLowerCase();
      const score = Number(p?.confidence ?? p?.score ?? 0) || 0;
      const description = String(p?.path_description || p?.pathDescription || '');
      const pathId = String(p?.path_id || p?.pathId || '');
      const pathType = String(p?.path_type || p?.pathType || '');
      for (const e of Array.isArray(p?.affected_entities) ? p.affected_entities : []) {
        const name = String(
          typeof e === 'string' ? e : e?.name || e?.entity_name || e?.subject_name || '',
        ).trim();
        if (!name) continue;
        const prev = scores.get(name);
        if (!prev) {
          scores.set(name, {
            level: lvl,
            score,
            description,
            pathIds: pathId ? [pathId] : [],
            types: new Set(pathType ? [pathType] : []),
          });
          continue;
        }
        if ((levelRank[lvl] ?? 0) > (levelRank[prev.level] ?? 0)) {
          prev.level = lvl;
          prev.description = description || prev.description;
        }
        if (score > prev.score) prev.score = score;
        if (pathId && !prev.pathIds.includes(pathId)) prev.pathIds.push(pathId);
        if (pathType) prev.types.add(pathType);
      }
    }
    const analysisId = lastAnalysisId || (report as any)?.analysis_id || null;
    let ok = 0;
    for (const entity of entities) {
      const name = entity.name?.trim();
      if (!name) continue;
      let calc = scores.get(name);
      if (!calc) {
        // 模糊匹配：风险主体名与路径 affected_entities 可能是全称/简称关系
        for (const [k, v] of scores.entries()) {
          if (name.includes(k) || k.includes(name)) {
            calc = v;
            break;
          }
        }
      }
      await governanceListApi.createBlacklist({
        subject_name: name,
        subject_id: entity.id || null,
        subject_type: (entity.type || 'COMPANY').toUpperCase(),
        risk_level: calc ? levelRank[calc.level] || 3 : 3,
        risk_score: calc ? calc.score || null : null,
        reason: calc
          ? `治理报告风险主体（${calc.level}，路径置信 ${calc.score}）`
          : '治理报告识别的风险主体',
        source: 'auto_analysis',
        analysis_id: analysisId,
        evidence_summary: calc?.description ? calc.description.slice(0, 500) : null,
        // 全属性快照：来源、路径证据、主体类型等，供黑名单详情展示
        source_attributes: {
          origin: 'governance_report',
          entity_type: (entity.type || 'COMPANY').toUpperCase(),
          risk_level: calc?.level ?? 'unknown',
          path_confidence: calc?.score ?? null,
          path_ids: calc?.pathIds ?? [],
          path_types: calc ? Array.from(calc.types) : [],
          path_description: calc?.description ? calc.description.slice(0, 500) : null,
          analysis_id: analysisId,
          reported_at: new Date().toISOString(),
        },
      });
      ok += 1;
    }
    return ok;
  };

  // 还原 KnowledgeQA 报告模板：标题 / reportId / 生成时间 / 风险等级 /
  // 分析主体 / 执行摘要 / 风险路径统计 / 治理计划等统一由 RiskReportPanel 渲染
  return (
    <div style={{ ...PANEL_WRAPPER, padding: 0, background: '#f5f7fa' }}>
      <RiskReportPanel
        report={report as RiskReport}
        stages={[]}
        community={null}
        entityCommunityMap={null}
        isLoading={false}
        error={null}
        currentSubgraph={subgraph}
        queryVersion={1}
        onAddEntitiesToBlacklist={addEntitiesToBlacklist}
      />
    </div>
  );
};
