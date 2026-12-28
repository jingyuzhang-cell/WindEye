import {
  ThunderboltOutlined,
  FileTextOutlined,
  ReloadOutlined,
  HistoryOutlined,
  EyeOutlined,
  FilePdfOutlined,
  FileWordOutlined,
  FileMarkdownOutlined,
  LoadingOutlined,
  TeamOutlined,
  ClusterOutlined,
  NodeIndexOutlined,
} from '@ant-design/icons';
import {
  Button,
  Card,
  Drawer,
  Empty,
  List,
  Modal,
  Space,
  Spin,
  Steps,
  Table,
  Tag,
  Typography,
  App,
  Tooltip,
  Progress,
} from 'antd';
import React, { useMemo, useState, useEffect, useRef, useCallback } from 'react';
import ReactMarkdown from 'react-markdown';
import type { RiskReport, RiskStage, CommunityResult, EntityCommunityMap, ReportHistoryItem, Subgraph, ResolvedEntity, RiskScores, GovernancePlan } from '../types/api';
import { NODE_TYPE_COLORS, NODE_TYPE_LABELS, getNodeDisplayName, resolveNodeTypeKey, resolveNodeNameField, truncateNodeName } from './graphStyles'
import CommunitySizeBarChart from './charts/CommunitySizeBarChart'

const { Title, Text, Paragraph } = Typography;

const RISK_LEVEL_COLORS: Record<string, string> = {
  high: '#f5222d',
  medium: '#fa8c16',
  low: '#52c41a',
  insufficient_evidence: '#94a3b8',
};

const RISK_LEVEL_LABELS: Record<string, string> = {
  high: '高风险',
  medium: '中风险',
  low: '低风险',
  insufficient_evidence: '证据不足',
};

const URGENCY_TAGS: Record<string, { color: string; label: string }> = {
  urgent: { color: '#f5222d', label: '紧急' },
  normal: { color: '#fa8c16', label: '一般' },
  low: { color: '#52c41a', label: '低' },
};

const COMMUNITY_PALETTE = ['#2563eb', '#7c3aed', '#16a34a', '#ea580c', '#dc2626', '#0891b2'];

/** 导入黑名单确认弹窗·行数据 */
interface BlacklistConfirmRow {
  key: string;
  id?: string;
  name: string;
  type: string;
  level?: string;
  score?: number;
  description?: string;
  removed: boolean;
}

/** 风险等级 → 确认弹窗标签（与导入黑名单 high→3 / medium→2 / low→1 口径一致） */
const BLACKLIST_LEVEL_META: Record<string, { color: string; label: string }> = {
  high: { color: 'red', label: '高风险' },
  medium: { color: 'orange', label: '中风险' },
  low: { color: 'green', label: '低风险' },
};

const STAGE_LABELS: Record<string, string> = {
  planning: '任务规划',
  retrieving: '图谱检索',
  entity_stats: '实体统计',
  community: '群体发现',
  analyzing: '协同治理',
  compliance: '合规匹配',
  reporting: '报告生成',
};

type GovernancePhase = {
  id: string;
  title: string;
  modules: string;
  description: string;
  stages: RiskStage['stage'][];
};

const GOVERNANCE_PHASES: GovernancePhase[] = [
  {
    id: 'entity',
    title: '实体识别',
    modules: 'Intent / Entity',
    description: '意图识别、文件解析、实体对齐',
    stages: ['planning'],
  },
  {
    id: 'community',
    title: '群体发现',
    modules: 'Evidence / Community',
    description: '证据子图、实体统计、群体发现',
    stages: ['retrieving', 'entity_stats', 'community'],
  },
  {
    id: 'risk_path',
    title: '风险传导',
    modules: 'RiskPath',
    description: '风险路径枚举、异常关系识别',
    stages: ['analyzing'],
  },
  {
    id: 'compliance',
    title: '合规分析',
    modules: 'Compliance / Scoring',
    description: '法规匹配、合规评分、风险定级',
    stages: ['compliance'],
  },
  {
    id: 'report',
    title: '治理报告',
    modules: 'Governance / Reporter',
    description: '治理决策、报告生成、结果输出',
    stages: ['reporting'],
  },
];

function getGovernancePhaseForStage(stage: RiskStage): number {
  const content = stage.content || '';
  if (stage.stage === 'analyzing' && /风险评分|多维度风险评分/.test(content)) {
    return 3;
  }
  if (stage.stage === 'analyzing' && /治理方案|治理决策|治理动作|协同治理方案/.test(content)) {
    return 4;
  }

  const matched = GOVERNANCE_PHASES.findIndex((phase) => phase.stages.includes(stage.stage));
  return matched >= 0 ? matched : 0;
}

function getGovernancePhaseIndex(stages: RiskStage[], report: RiskReport | null): number {
  if (report) return GOVERNANCE_PHASES.length;
  if (!stages.length) return 0;

  return Math.max(...stages.map(getGovernancePhaseForStage));
}

function getGovernanceProgressPercent(activePhase: number, report: RiskReport | null): number {
  if (report) return 100;
  return Math.min(95, Math.max(8, Math.round(((activePhase + 0.35) / GOVERNANCE_PHASES.length) * 100)));
}

function inferClientEntityType(name: string): string {
  if (!name) return 'COMPANY'
  if (/公司|集团|有限|股份|实业|科技|投资|控股|银行|基金|证券|保险|信托|租赁|保理|资本|产业/.test(name)) return 'COMPANY'
  if (/律师|法官|董事长|总经理|法定代表人|股东|监事|董事|经理|主任|行长|总裁/.test(name)) return 'PERSON'
  if (/^[一-鿿]{2,4}$/.test(name) && !/公司|事件|风险|法|条例|规定|集团|有限|银行/.test(name)) return 'PERSON'
  if (/事件|事故|案件|诉讼|处罚|仲裁|纠纷|争议|违约|违规|违法|资金占用|冻结|判决|裁定/.test(name)) return 'EVENT'
  if (/风险|因子|指标|预警|异常|波动/.test(name)) return 'RiskFactor'
  if (/法$|条例$|办法$|规定$|细则$/.test(name)) return 'Regulation'
  return 'COMPANY'
}

function getNodeDisplayType(node: any): string {
  const raw = String(node?.type || node?.label || node?.labels?.[0] || node?.properties?.type || '');
  // Map through NODE_TYPE_LABELS if available, otherwise infer from name
  const mapped = NODE_TYPE_LABELS[raw] || '';
  if (mapped && !/^(NODE|Entity|Subject|Event|Feature|Regulation)$/i.test(raw)) {
    return mapped;
  }
  // Fallback: infer type from node name
  const name = getNodeDisplayName(node);
  const inferred = inferClientEntityType(name);
  return NODE_TYPE_LABELS[inferred] || mapped || inferred;
}

function getGraphCounts(graph: any): { nodes: number; edges: number } {
  return {
    nodes: Array.isArray(graph?.nodes) ? graph.nodes.length : 0,
    edges: Array.isArray(graph?.edges) ? graph.edges.length : 0,
  };
}

function getEdgeEndpoint(edge: any, key: 'source' | 'target'): string {
  const value = edge?.[key] ?? edge?.[`${key}_id`] ?? edge?.[`${key}Id`];
  if (typeof value === 'object' && value !== null) {
    return String(value.id || value.name || '');
  }
  return String(value || '');
}

function formatTimestamp(ts?: string): string {
  if (!ts) return new Date().toISOString().replace('T', ' ').slice(0, 19);
  return ts;
}

function generateReportId(ts?: string): string {
  const d = ts ? new Date(ts) : new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  const seq = String(d.getTime() % 100000).padStart(5, '0');
  return `WIND-RPT-${y}${m}${day}-${seq}`;
}

interface RiskReportPanelProps {
  report: RiskReport | null;
  stages: RiskStage[];
  community: CommunityResult | null;
  entityCommunityMap: EntityCommunityMap | null;
  isLoading: boolean;
  error: string | null;
  onRetry?: () => void;
  onJumpToGraph?: (entityId: string, entityName: string, entityType: string) => void;
  onAddToContext?: (entityId: string, entityName: string, entityType: string) => void;
  queryText?: string;
  currentSubgraph?: Subgraph | null;
  resolvedEntities?: ResolvedEntity[];
  riskScores?: RiskScores | null;
  governancePlan?: GovernancePlan | null;
  complianceScores?: Record<string, number> | null;
  queryVersion?: number;
  /** 协同监管：风险主体区块附加「计算并导入黑名单」按钮（返回导入数量） */
  onAddEntitiesToBlacklist?: (entities: Array<{ id?: string; name: string; type: string }>) => Promise<number>;
}

const RiskReportPanel: React.FC<RiskReportPanelProps> = React.memo(({
  report,
  stages,
  community,
  entityCommunityMap,
  isLoading,
  error,
  onRetry,
  onJumpToGraph,
  onAddToContext,
  queryText,
  currentSubgraph,
  resolvedEntities,
  governancePlan: governancePlanProp,
  queryVersion,
  onAddEntitiesToBlacklist,
}) => {
  const { message } = App.useApp();
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyReports, setHistoryReports] = useState<ReportHistoryItem[]>([]);
  const [showAllPaths, setShowAllPaths] = useState(false);
  const [highlightSection, setHighlightSection] = useState<string | null>(null);
  const [addingToBlacklist, setAddingToBlacklist] = useState(false);
  const [blacklistConfirmOpen, setBlacklistConfirmOpen] = useState(false);
  const [blacklistRows, setBlacklistRows] = useState<BlacklistConfirmRow[]>([]);
  const finalReportRef = useRef<HTMLDivElement>(null);

  const reportId = report?.report_id || generateReportId(report?.generated_at);

  const governancePlan = governancePlanProp || (report as any)?.governance_plan as GovernancePlan | null;

  useEffect(() => {
    if (queryVersion === undefined) return
    setShowAllPaths(false)
    setHighlightSection(null)
  }, [queryVersion])

  const { highCount, mediumCount, lowCount, sortedEntities } = useMemo(() => {
    if (!report) {
      return { highCount: 0, mediumCount: 0, lowCount: 0, sortedEntities: [] };
    }

    let high = 0, medium = 0, low = 0;
    for (const path of report.risk_paths || []) {
      if (path.risk_level === 'high') high++;
      else if (path.risk_level === 'medium') medium++;
      else low++;
    }

    const entityCounts = new Map<string, { count: number; types: Set<string> }>();
    for (const path of report.risk_paths || []) {
      for (const entity of path.affected_entities || []) {
        const existing = entityCounts.get(entity);
        if (existing) {
          existing.count++;
        } else {
          entityCounts.set(entity, { count: 1, types: new Set() });
        }
      }
    }
    for (const anomaly of report.anomaly_findings || []) {
      for (const entity of anomaly.affected_entities || []) {
        const existing = entityCounts.get(entity);
        if (existing) {
          existing.count++;
        } else {
          entityCounts.set(entity, { count: 1, types: new Set() });
        }
      }
    }

    const sorted = Array.from(entityCounts.entries())
      .sort((a, b) => b[1].count - a[1].count)
      .slice(0, 10);

    return { highCount: high, mediumCount: medium, lowCount: low, sortedEntities: sorted };
  }, [report]);

  const activeGovernancePhase = getGovernancePhaseIndex(stages, report);
  const governanceProgressPercent = getGovernanceProgressPercent(activeGovernancePhase, report);
  const latestStageText = stages[stages.length - 1]?.content || '正在创建协同治理上下文...';

  const loadHistory = async () => {
    setHistoryOpen(true);
    setHistoryLoading(true);
    try {
      const resp = await fetch('/api/v1/risk/reports');
      if (resp.ok) {
        const data = await resp.json();
        const items = Array.isArray(data) ? data : (data.data || data.reports || []);
        setHistoryReports(items);
      }
    } catch {
      // silent
    } finally {
      setHistoryLoading(false);
    }
  };

  const loadHistoryReport = async (id: string) => {
    try {
      const resp = await fetch(`/api/v1/risk/reports/${id}`);
      if (resp.ok) {
        const data = await resp.json();
        message.success('报告已加载');
        setHistoryOpen(false);
        window.dispatchEvent(new CustomEvent('loadRiskReport', { detail: data }));
      }
    } catch {
      message.error('加载报告失败');
    }
  };

  const handleExportMD = () => {
    if (!report?.markdown_report) return;
    const header = `# 资本市场风险协同监管与可信安全评测工具 — 协同治理报告\n\n**报告编号**: ${reportId}\n**生成时间**: ${formatTimestamp(report.generated_at)}\n**查询**: ${queryText || report.query_summary || '-'}\n\n---\n\n`;
    const blob = new Blob([header + report.markdown_report], { type: 'text/markdown' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${reportId}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleExportPDF = () => {
    window.print();
  };

  const handleExportWord = async () => {
    if (!report) return;
    const hide = message.loading('正在生成 Word 文档...', 0);
    try {
      const directDownloadUrl = report.export_files?.docx?.downloadUrl || report.report_download_url;
      if (directDownloadUrl) {
        const resp = await fetch(directDownloadUrl);
        if (!resp.ok) {
          throw new Error(`下载失败: ${resp.status}`);
        }
        const blob = await resp.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = report.export_files?.docx?.fileName || `${reportId}.docx`;
        a.click();
        URL.revokeObjectURL(url);
        message.success('Word 文档已下载');
        return;
      }
      const resp = await fetch('/api/v1/risk/reports/export-docx', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          report,
          reportId,
          queryText: queryText || report.query_summary || '-',
        }),
      });
      if (!resp.ok) {
        throw new Error(`导出失败: ${resp.status}`);
      }
      const blob = await resp.blob();
      if (blob.type.includes('application/json')) {
        const text = await blob.text();
        throw new Error(text || '导出失败');
      }
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${reportId}.docx`;
      a.click();
      URL.revokeObjectURL(url);
      message.success('Word 文档已生成');
    } catch (err: any) {
      message.error(err?.message || 'Word 导出失败');
    } finally {
      hide();
    }
  };

  const scrollToSection = (key: string) => {
    const el = document.getElementById(`risk-section-${key}`);
    el?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const sortedPaths = useMemo(() => {
    if (!report?.risk_paths) return [];
    const order = { high: 0, medium: 1, low: 2 };
    return [...report.risk_paths].sort(
      (a, b) => (order[a.risk_level] ?? 3) - (order[b.risk_level] ?? 3)
    );
  }, [report]);

  const displayedPaths = showAllPaths ? sortedPaths : sortedPaths.slice(0, 5);

  // Entity stats: priority → report.entity_stats → currentSubgraph.nodes → resolvedEntities → subgraph_summary
  const entityStats = report?.entity_stats;
  const totalEntities =
    entityStats?.total_entities
    || currentSubgraph?.nodes?.length
    || resolvedEntities?.length
    || report?.subgraph_summary?.node_count
    || 0;
  const topEntities = entityStats?.top_entities || [];

  // Community info from new API (community_info) or fallback from community prop
  const communityInfo = report?.community_info;
  const communities = communityInfo?.communities || community?.communities || [];
  const seededCommunityData: any = {
    ...(community || {}),
    ...(communityInfo || {}),
  };
  const communitySubgraph = seededCommunityData.subgraph || currentSubgraph;
  const connectedCommunitySubgraph = seededCommunityData.connected_subgraph || seededCommunityData.connectedSubgraph || currentSubgraph;
  const seedNodes = seededCommunityData.seed_nodes || seededCommunityData.seedNodes || [];
  const mergedEntityCommunityMap = seededCommunityData.entity_community_map || seededCommunityData.entityCommunityMap || entityCommunityMap || report?.entity_community_map;
  const subgraphCounts = getGraphCounts(communitySubgraph);
  const connectedSubgraphCounts = getGraphCounts(connectedCommunitySubgraph);
  const communityAlgorithm = seededCommunityData.algorithm || seededCommunityData.selected_method || seededCommunityData.method;

  const riskSubjects = useMemo(() => {
    const seen = new Set<string>();
    const subjects: { id: string; name: string; type: string; source: string }[] = [];
    const add = (raw: any, fallbackName: string, type?: string, id?: string, source = '识别') => {
      // 没有任何真实名称字段的节点（仅业务 id / 内部 elementId）在报告中隐藏
      let cleanName = '';
      if (raw && typeof raw === 'object') {
        if (!resolveNodeNameField(raw)) return;
        cleanName = getNodeDisplayName(raw);
      } else {
        cleanName = String(raw || fallbackName || '').trim();
      }
      if (!cleanName || seen.has(cleanName)) return;
      // 兜底名称（类型中文名 + 业务 id 短码 / 未命名实体）也不展示
      if (/^[\u4e00-\u9fa5]+·e_\d+$/.test(cleanName) || cleanName === '未命名实体') return;
      seen.add(cleanName);
      subjects.push({
        id: id || cleanName,
        name: cleanName,
        type: type || inferClientEntityType(cleanName),
        source,
      });
    };

    (resolvedEntities || []).forEach((entity: any) => {
      add(entity, '', entity.type || entity.label || resolveNodeTypeKey(entity), entity.kg_node_id || entity.id, '实体对齐');
    });
    topEntities.forEach((entity: any) => add(entity, '', entity.type || resolveNodeTypeKey(entity), entity.id, '图谱统计'));
    sortedEntities.forEach(([name]) => add(name, '', inferClientEntityType(name), name, '风险涉及'));
    (currentSubgraph?.nodes || []).forEach((node: any) => {
      add(node, '', node.type || resolveNodeTypeKey(node), node.id, '子图');
    });

    return subjects.slice(0, 12);
  }, [resolvedEntities, topEntities, sortedEntities, currentSubgraph]);

  /** 从风险路径聚合主体风险信息（与导入黑名单口径一致，供确认弹窗展示） */
  const riskInfoByName = useMemo(() => {
    const map = new Map<string, { level: string; score: number; description: string }>();
    const levelRank: Record<string, number> = { high: 3, medium: 2, low: 1 };
    for (const p of Array.isArray((report as any)?.risk_paths) ? (report as any).risk_paths : []) {
      const lvl = String(p?.risk_level || p?.riskLevel || 'medium').toLowerCase();
      const score = Number(p?.confidence ?? p?.score ?? 0) || 0;
      const description = String(p?.path_description || p?.pathDescription || '');
      for (const e of Array.isArray(p?.affected_entities) ? p.affected_entities : []) {
        const name = String(
          typeof e === 'string' ? e : e?.name || e?.entity_name || e?.subject_name || '',
        ).trim();
        if (!name) continue;
        const prev = map.get(name);
        if (!prev) {
          map.set(name, { level: lvl, score, description });
          continue;
        }
        if ((levelRank[lvl] ?? 0) > (levelRank[prev.level] ?? 0)) {
          prev.level = lvl;
          prev.description = description || prev.description;
        }
        if (score > prev.score) prev.score = score;
      }
    }
    return map;
  }, [report]);

  const matchRiskInfo = useCallback(
    (name: string) => {
      let info = riskInfoByName.get(name);
      if (!info) {
        for (const [k, v] of riskInfoByName.entries()) {
          if (name.includes(k) || k.includes(name)) {
            info = v;
            break;
          }
        }
      }
      return info;
    },
    [riskInfoByName],
  );

  /** 打开导入黑名单确认弹窗（默认全部保留，可逐行剔除） */
  const openBlacklistConfirm = () => {
    setBlacklistRows(
      riskSubjects.map((s) => {
        const info = matchRiskInfo(s.name);
        return {
          key: s.id || s.name,
          id: s.id,
          name: s.name,
          type: s.type,
          level: info?.level,
          score: info?.score,
          description: info?.description,
          removed: false,
        };
      }),
    );
    setBlacklistConfirmOpen(true);
  };

  const toggleBlacklistRemove = (key: string) => {
    setBlacklistRows((prev) =>
      prev.map((r) => (r.key === key ? { ...r, removed: !r.removed } : r)),
    );
  };

  const handleBlacklistConfirm = async () => {
    const kept = blacklistRows.filter((r) => !r.removed);
    if (kept.length === 0) {
      message.warning('请至少保留一个主体再导入');
      return;
    }
    setAddingToBlacklist(true);
    try {
      const count = await onAddEntitiesToBlacklist!(
        kept.map((r) => ({ id: r.id, name: r.name, type: r.type })),
      );
      message.success(count > 0 ? `已计算风险并导入黑名单（${count} 个主体）` : '未找到可导入的主体');
      setBlacklistConfirmOpen(false);
    } catch (err: any) {
      message.error(`导入黑名单失败：${err?.message || err}`);
    } finally {
      setAddingToBlacklist(false);
    }
  };

  const seedFlowNodes = useMemo(() => {
    const normalized = (Array.isArray(seedNodes) ? seedNodes : [])
      .filter((node: any) => resolveNodeNameField(node))
      .map((node: any) => ({
        id: String(node.id || node.kg_node_id || getNodeDisplayName(node)),
        name: getNodeDisplayName(node),
        type: getNodeDisplayType(node),
      }))
      .filter((node: any) => node.name);
    if (normalized.length > 0) return normalized;
    return riskSubjects;
  }, [seedNodes, riskSubjects]);

  const communityIdByNode = useMemo(() => {
    const map = new Map<string, number>();
    const entityEntries = (mergedEntityCommunityMap as any)?.entities || [];
    entityEntries.forEach((entry: any) => {
      const communityId = entry?.communities?.[0]?.community_id;
      if (communityId === undefined || communityId === null) return;
      [entry.id, entry.name].filter(Boolean).forEach((key) => map.set(String(key), Number(communityId)));
    });
    communities.forEach((comm: any) => {
      const communityId = Number(comm.community_id ?? comm.id ?? 0);
      (comm.member_ids || []).forEach((id: any) => map.set(String(id), communityId));
      (comm.members || []).forEach((member: any) => {
        [member.id, member.name].filter(Boolean).forEach((key) => map.set(String(key), communityId));
      });
      (comm.top_entities || comm.core_nodes || []).forEach((member: any) => {
        [member.id, member.name].filter(Boolean).forEach((key) => map.set(String(key), communityId));
      });
    });
    return map;
  }, [mergedEntityCommunityMap, communities]);

  // ── Chart data: communities for bar chart and cards ──
  const communityChartData = useMemo(() => {
    // Build node-id→labels lookup from subgraph to infer dominant layer
    const graphNodes = connectedCommunitySubgraph?.nodes || communitySubgraph?.nodes || currentSubgraph?.nodes || [];
    const nodeLabels = new Map<string, string[]>();
    for (const node of graphNodes) {
      const nid = String(node.id ?? node.name ?? "");
      if (!nid) continue;
      const labels = Array.isArray(node.labels)
        ? node.labels
        : Array.isArray(node.label)
          ? node.label
          : node.type
            ? [node.type]
            : [];
      nodeLabels.set(nid, labels.map(String));
    }

    // Infer label distribution and dominant layer from community members when API data is absent
    return (Array.isArray(communities) ? communities : []).map((comm: any) => {
      const cid = Number(comm.communityId ?? comm.community_id ?? comm.id ?? 0);
      const size = Number(comm.size ?? comm.members?.length ?? 0);

      let dominantLayer = String(comm.dominantLayer ?? comm.dominant_layer ?? "-");
      let labelDistribution = (comm.labelDistribution ?? comm.label_distribution ?? {}) as Record<string, number>;

      // If no label distribution from API, build it from subgraph node metadata
      if (Object.keys(labelDistribution).length === 0) {
        const dist: Record<string, number> = {};
        const memberNodeIds = comm.memberIds ?? comm.member_ids ?? [];
        const members = comm.members ?? [];
        for (const id of memberNodeIds) {
          const labels = nodeLabels.get(String(id)) ?? ["Unknown"];
          for (const label of labels) dist[label] = (dist[label] || 0) + 1;
        }
        if (Object.keys(dist).length === 0) {
          for (const member of members) {
            const labels = Array.isArray(member.labels) ? member.labels : member.type ? [member.type] : ["Unknown"];
            for (const label of labels) dist[String(label)] = (dist[String(label)] || 0) + 1;
          }
        }
        labelDistribution = dist;
        if (dominantLayer === "-") {
          dominantLayer = Object.entries(dist).sort((a, b) => b[1] - a[1])[0]?.[0] || "-";
        }
      }

      return {
        communityId: cid,
        size,
        dominantLayer,
        labelDistribution,
      };
    });
  }, [communities, connectedCommunitySubgraph, communitySubgraph, currentSubgraph]);

  // ── Derive community edges from subgraph & entity-community map ──
  const derivedCommunityEdges = useMemo(() => {
    const graphEdges = connectedCommunitySubgraph?.edges || communitySubgraph?.edges || currentSubgraph?.edges || [];
    if (!graphEdges.length || !communityIdByNode.size) return [];

    const edgeCounts = new Map<string, {
      sourceCommunity: number;
      targetCommunity: number;
      relationCount: number;
      relations: Set<string>;
    }>();

    for (const edge of graphEdges) {
      const src = String(getEdgeEndpoint(edge, "source"));
      const tgt = String(getEdgeEndpoint(edge, "target"));
      const srcCid = communityIdByNode.get(src);
      const tgtCid = communityIdByNode.get(tgt);
      if (srcCid == null || tgtCid == null || srcCid === tgtCid) continue;

      const key = srcCid < tgtCid ? `${srcCid}-${tgtCid}` : `${tgtCid}-${srcCid}`;
      const existing = edgeCounts.get(key);
      const rel = String(edge.relation || edge.type || edge.label || "");
      if (existing) {
        existing.relationCount += 1;
        if (rel) existing.relations.add(rel);
      } else {
        edgeCounts.set(key, {
          sourceCommunity: srcCid < tgtCid ? srcCid : tgtCid,
          targetCommunity: srcCid < tgtCid ? tgtCid : srcCid,
          relationCount: 1,
          relations: new Set([rel]),
        });
      }
    }

    return Array.from(edgeCounts.values()).map((e) => ({
      sourceCommunity: e.sourceCommunity,
      targetCommunity: e.targetCommunity,
      relationCount: e.relationCount,
      riskLevel: e.relationCount > 5 ? "high" : e.relationCount > 2 ? "medium" : "low",
      mainRelations: Array.from(e.relations).slice(0, 5),
    }));
  }, [connectedCommunitySubgraph, communitySubgraph, currentSubgraph, communityIdByNode]);

  const compactSeedNames = seedFlowNodes.slice(0, 3).map((node) => node.name);
  const visibleCommunities = communities;

  const hasFinalReportText = Boolean(report?.executive_summary || report?.markdown_report || report?.integrated_report);
  const structuredReportSections = report?.report_sections || [];
  const hasRiskPathResult = sortedPaths.length > 0;
  const hasCommunityResult = communities.length > 0 || subgraphCounts.nodes > 0 || riskSubjects.length > 0;
  const isInsufficientEvidence = String(report?.overall_risk_level || '') === 'insufficient_evidence'
    || report?.risk_scores?.level === 'insufficient_evidence';
  const partialMissingItems = [
    !hasRiskPathResult ? '风险传导路径' : '',
    !(report?.compliance_matches?.length) ? '合规匹配' : '',
    !hasFinalReportText ? '完整报告正文' : '',
  ].filter(Boolean);
  const reportCompletenessLabel = hasFinalReportText && hasRiskPathResult
    ? '完整报告'
    : isInsufficientEvidence
      ? '证据不足报告'
      : '部分结果';
  const fallbackExecutiveSummary = report
    ? `当前已完成${riskSubjects.length || totalEntities || 0}个风险主体识别${hasCommunityResult ? '、群体发现' : ''}${hasRiskPathResult ? '、风险路径分析' : ''}。${partialMissingItems.length > 0 ? `尚缺少${partialMissingItems.join('、')}，建议确认实体别名并补齐图谱关系后重新分析。` : '正在汇总治理结论。'}`
    : '';

  // ── Empty state ──
  if (!report && !isLoading && stages.length === 0) {
    return (
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', height: '100%' }}>
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={
            <div>
              <Text style={{ color: '#475569', fontSize: 14, display: 'block' }}>
                输入协同治理相关问题，生成协同治理报告
              </Text>
              <Text style={{ color: '#94A3B8', fontSize: 12 }}>
                实体识别 → 群体发现 → 风险传导 → 合规分析 → 治理报告
              </Text>
            </div>
          }
        />
      </div>
    );
  }

  if (!report && !isLoading && stages.length > 0) {
    return (
      <div style={{ height: '100%', overflow: 'auto', padding: '24px 28px' }}>
        <Card
          bordered
          style={{ maxWidth: 720, margin: '40px auto', borderRadius: 8, borderColor: '#dbeafe' }}
        >
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={
              <div>
                <Text strong style={{ color: '#1e293b', fontSize: 15, display: 'block', marginBottom: 6 }}>
                  本轮分析尚未形成完整治理报告
                </Text>
                <Text style={{ color: '#64748b', fontSize: 13 }}>
                  已完成阶段：{stages.length} 个；最新状态：{stages[stages.length - 1]?.content || '等待报告生成'}。
                </Text>
              </div>
            }
          />
          <Steps
            size="small"
            direction="vertical"
            style={{ marginTop: 18 }}
            current={Math.max(stages.length - 1, 0)}
            items={stages.slice(-6).map((stage) => ({
              title: STAGE_LABELS[stage.stage] || stage.stage,
              description: stage.content,
              status: 'finish' as const,
            }))}
          />
        </Card>
      </div>
    );
  }

  return (
    <div className="risk-report-panel" style={{ height: '100%', overflow: 'auto', padding: '12px 16px' }}>
      <style>{`
        @media print {
          body * { visibility: hidden; }
          .risk-report-panel, .risk-report-panel * { visibility: visible; }
          .risk-report-panel { position: absolute; left: 0; top: 0; width: 100%; padding: 20px 40px !important; }
          .no-print { display: none !important; }
        }
        @keyframes sectionHighlight {
          0%, 100% { border-color: #e2e8f0; }
          50% { border-color: #2855D1; box-shadow: 0 0 12px rgba(40,85,209,0.15); }
        }
      `}</style>

      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        {/* ── Error state ── */}
        {error && !report && (
          <Card style={{ borderRadius: 8 }}>
            <div style={{ textAlign: 'center', padding: 24 }}>
              <Text type="danger" style={{ fontSize: 14, display: 'block', marginBottom: 12 }}>
                协同治理分析失败: {error}
              </Text>
              {onRetry && (
                <Button icon={<ReloadOutlined />} onClick={onRetry}>重试</Button>
              )}
            </div>
          </Card>
        )}

        {report && (
          <>
            {/* ═══ Report Header ═══ */}
            <Card size="small" style={{ borderRadius: 8 }} className="no-print">
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <div
                    style={{
                      width: 36,
                      height: 36,
                      borderRadius: 8,
                      background: 'linear-gradient(135deg, #2855D1 0%, #1A44B5 100%)',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      color: '#fff',
                      fontWeight: 700,
                      fontSize: 16,
                      flexShrink: 0,
                    }}
                  >
                    W
                  </div>
                  <div>
                    <Title level={5} style={{ margin: 0, fontSize: 15 }}>
                      <ThunderboltOutlined style={{ marginRight: 6, color: '#FFC101' }} />
                      协同治理报告
                    </Title>
                    <Text type="secondary" style={{ fontSize: 11 }}>
                      {reportId} · {formatTimestamp(report.generated_at)}
                    </Text>
                  </div>
                </div>
                <Space>
                  <Tooltip title="历史报告">
                    <Button size="small" icon={<HistoryOutlined />} onClick={loadHistory} />
                  </Tooltip>
                  <Tooltip title="导出 Markdown">
                    <Button size="small" icon={<FileMarkdownOutlined />} onClick={handleExportMD} />
                  </Tooltip>
                  <Tooltip title="导出 Word">
                    <Button size="small" icon={<FileWordOutlined />} onClick={handleExportWord} />
                  </Tooltip>
                  <Tooltip title="导出 PDF">
                    <Button size="small" icon={<FilePdfOutlined />} onClick={handleExportPDF} />
                  </Tooltip>
                </Space>
              </div>
              {queryText && (
                <div style={{ marginTop: 6, padding: '4px 10px', background: '#f8fafc', borderRadius: 6 }}>
                  <Text type="secondary" style={{ fontSize: 11 }}>
                    查询: {queryText}
                  </Text>
                </div>
              )}
              <div style={{ marginTop: 12, display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                {[
                  { key: 'entity-stats', label: '风险主体', icon: <TeamOutlined />, color: '#2855D1' },
                  { key: 'community', label: '群体发现', icon: <ClusterOutlined />, color: '#722ed1' },
                  { key: 'risk-paths', label: '风险传导路径', icon: <NodeIndexOutlined />, color: '#f5222d' },
                  { key: 'final-report', label: '协同治理社区报告', icon: <FileTextOutlined />, color: '#0f766e' },
                ].map((step, idx, arr) => (
                  <React.Fragment key={step.key}>
                    <Button
                      size="small"
                      type="text"
                      icon={step.icon}
                      onClick={() => scrollToSection(step.key)}
                      style={{ color: step.color, padding: '0 6px', height: 24 }}
                    >
                      {step.label}
                    </Button>
                    {idx < arr.length - 1 && <Text type="secondary" style={{ fontSize: 12 }}>→</Text>}
                  </React.Fragment>
                ))}
              </div>
              <div
                style={{
                  marginTop: 10,
                  padding: '8px 10px',
                  borderRadius: 8,
                  background: hasFinalReportText && hasRiskPathResult ? '#f0fdf4' : '#fff7e6',
                  border: hasFinalReportText && hasRiskPathResult ? '1px solid #bbf7d0' : '1px solid #ffd591',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  gap: 10,
                  flexWrap: 'wrap',
                }}
              >
                <Space size={6} wrap>
                  <Tag color={hasFinalReportText && hasRiskPathResult ? 'success' : isInsufficientEvidence ? 'default' : 'warning'} style={{ margin: 0 }}>
                    {reportCompletenessLabel}
                  </Tag>
                  <Text style={{ fontSize: 12, color: '#475569' }}>
                    已展示：{[
                      riskSubjects.length ? '风险主体' : '',
                      hasCommunityResult ? '群体发现' : '',
                      hasRiskPathResult ? '风险传导' : '',
                      report?.compliance_matches?.length ? '合规分析' : '',
                      hasFinalReportText ? '报告正文' : '',
                    ].filter(Boolean).join('、') || '等待结果'}
                  </Text>
                </Space>
                {partialMissingItems.length > 0 && (
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    待补充：{partialMissingItems.join('、')}
                  </Text>
                )}
              </div>
            </Card>

            {/* ═══ Section 1: 风险主体 ═══ */}
            <div id="risk-section-entity-stats">
              <Card
                size="small"
                style={{
                  borderRadius: 8,
                  ...(highlightSection === 'entity-stats' ? { animation: 'sectionHighlight 1s ease-in-out 2' } : {}),
                }}
                title={
                  <span style={{ fontSize: 13 }}>
                    <TeamOutlined style={{ marginRight: 8, color: '#2855D1' }} />
                    风险主体
                    <Tag style={{ marginLeft: 8, fontSize: 10 }}>{riskSubjects.length || totalEntities} 个主体</Tag>
                  </span>
                }
                extra={
                  onAddEntitiesToBlacklist && riskSubjects.length > 0 ? (
                    <Button
                      type="primary"
                      size="small"
                      loading={addingToBlacklist}
                      onClick={openBlacklistConfirm}
                    >
                      计算风险并导入黑名单
                    </Button>
                  ) : undefined
                }
              >
                {riskSubjects.length > 0 ? (
                  <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                    {riskSubjects.map((entity) => {
                      const color = (NODE_TYPE_COLORS as Record<string, string>)[entity.type] || '#2855D1';
                      const label = (NODE_TYPE_LABELS as Record<string, string>)[entity.type] || entity.type;
                      return (
                        <Tag
                          key={entity.id}
                          style={{
                            margin: 0,
                            borderRadius: 6,
                            fontSize: 12,
                            padding: '4px 8px',
                            cursor: onAddToContext ? 'pointer' : 'default',
                            background: `${color}10`,
                            border: `1px solid ${color}40`,
                            color,
                          }}
                          onClick={() => {
                            onAddToContext?.(entity.id, entity.name, entity.type);
                            if (onAddToContext) {
                              message.success(`已加入对话上下文：${entity.name}`);
                            }
                          }}
                          title={onAddToContext ? '加入对话上下文' : undefined}
                        >
                          {truncateNodeName(entity.name)}
                          <span style={{ color: '#94a3b8', marginLeft: 6, fontSize: 10 }}>{label}</span>
                        </Tag>
                      );
                    })}
                  </div>
                ) : (
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {isLoading ? '风险主体识别中...' : '暂无可展示的风险主体'}
                  </Text>
                )}
              </Card>
            </div>

            {/* ═══ Section 2: 群体发现 ═══ */}
            <div id="risk-section-community">
              <Card
                size="small"
                style={{
                  borderRadius: 8,
                  ...(highlightSection === 'community' ? { animation: 'sectionHighlight 1s ease-in-out 2' } : {}),
                }}
                title={
                  <span style={{ fontSize: 13 }}>
                    <ClusterOutlined style={{ marginRight: 8, color: '#722ed1' }} />
                    群体发现
                    {communities.length > 0 && (
                      <Tag style={{ marginLeft: 8, fontSize: 10 }}>{communities.length} 个群体</Tag>
                    )}
                  </span>
                }
              >
                <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: 10,
                      flexWrap: 'wrap',
                      padding: '8px 10px',
                      borderRadius: 8,
                      background: '#f8fafc',
                      border: '1px solid #e2e8f0',
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap', minWidth: 0 }}>
                      <Tag style={{ margin: 0, borderRadius: 6, color: '#b45309', background: '#fffbeb', borderColor: '#fde68a' }}>
                        <ThunderboltOutlined style={{ marginRight: 4 }} />
                        风险主体种子 {seedFlowNodes.length} 个
                      </Tag>
                      {compactSeedNames.length > 0 && (
                        <Text type="secondary" style={{ fontSize: 11 }}>
                          {compactSeedNames.join('、')}{seedFlowNodes.length > compactSeedNames.length ? ` 等 ${seedFlowNodes.length} 个` : ''}
                        </Text>
                      )}
                    </div>
                  </div>
                  {/* ── Community Size Bar Chart ── */}
                  {communityChartData.length > 0 && (
                    <div style={{
                      borderRadius: 8,
                      border: "1px solid #e2e8f0",
                      background: "#fff",
                      padding: "12px 8px 8px",
                      marginBottom: 8,
                    }}>
                      <Text strong style={{ fontSize: 13, display: "block", marginBottom: 4, paddingLeft: 4 }}>
                        群体规模分布
                      </Text>
                      <CommunitySizeBarChart
                        communities={communityChartData}
                        height={220}
                      />
                    </div>
                  )}

                  {/* ── Community Analysis Charts ── */}
                  <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>

                    {/* Info footer */}
                    <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
                      {connectedSubgraphCounts.nodes > 0 && (
                        <Text type="secondary" style={{ fontSize: 11 }}>
                          子图规模: {connectedSubgraphCounts.nodes || subgraphCounts.nodes} 节点 / {connectedSubgraphCounts.edges || subgraphCounts.edges} 关系
                          {communityAlgorithm && (
                            <Tag style={{ fontSize: 10, marginLeft: 6 }}>算法: {communityAlgorithm}</Tag>
                          )}
                        </Text>
                      )}
                    </div>
                  </div>
                </div>
              </Card>
            </div>

            {/* ═══ Section 3: 风险传导路径 ═══ */}
            <div id="risk-section-risk-paths">
              {sortedPaths.length > 0 ? (
                <Card
                  size="small"
                  style={{
                    borderRadius: 8,
                    ...(highlightSection === 'risk-paths' ? { animation: 'sectionHighlight 1s ease-in-out 2' } : {}),
                  }}
                  title={
                    <span style={{ fontSize: 13 }}>
                      <NodeIndexOutlined style={{ marginRight: 8, color: '#f5222d' }} />
                      风险传导路径 ({sortedPaths.length})
                    </span>
                  }
                  extra={
                    <Space size={4}>
                      <Tag color="error" style={{ fontSize: 10, borderRadius: 4 }}>高风险 {highCount}</Tag>
                      <Tag color="warning" style={{ fontSize: 10, borderRadius: 4 }}>中风险 {mediumCount}</Tag>
                      <Tag color="success" style={{ fontSize: 10, borderRadius: 4 }}>低风险 {lowCount}</Tag>
                    </Space>
                  }
                >
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                      {displayedPaths.map((path) => (
                        <div
                          key={path.path_id}
                          style={{
                            padding: '10px 12px',
                            background: '#f8fafc',
                            borderRadius: 6,
                            borderLeft: `4px solid ${RISK_LEVEL_COLORS[path.risk_level] || '#fa8c16'}`,
                          }}
                        >
                          <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 4, flexWrap: 'wrap' }}>
                            <Tag color={RISK_LEVEL_COLORS[path.risk_level]} style={{ fontSize: 10, borderRadius: 4, lineHeight: '18px', margin: 0 }}>
                              {path.risk_level === 'high' ? '高风险' : path.risk_level === 'medium' ? '中风险' : '低风险'}
                            </Tag>
                            <Text strong style={{ fontSize: 12 }}>{path.path_id}</Text>
                            {path.confidence !== undefined && (
                              <Tag style={{ fontSize: 10, borderRadius: 4, lineHeight: '18px', margin: 0, background: '#f0f5ff', border: '1px solid #d6e4ff', color: '#2855D1' }}>
                                {(path.confidence * 100).toFixed(0)}%
                              </Tag>
                            )}
                            {onJumpToGraph && path.affected_entities?.length > 0 && (
                              <Button
                                size="small"
                                type="link"
                                icon={<EyeOutlined />}
                                style={{ fontSize: 10, padding: 0, height: 20 }}
                                onClick={() => onJumpToGraph(path.affected_entities[0], path.affected_entities[0], 'Entity')}
                              >
                                查看图谱
                              </Button>
                            )}
                          </div>
                          {((path as any).community_path?.length > 0) && (
                            <div style={{ marginBottom: 4, display: 'flex', alignItems: 'center', gap: 4, flexWrap: 'wrap' }}>
                              <Text type="secondary" style={{ fontSize: 10 }}>社区路径:</Text>
                              {(path as any).community_path.map((cid: number, idx: number, arr: number[]) => (
                                <React.Fragment key={cid}>
                                  <Tag
                                    style={{
                                      margin: 0, borderRadius: 4, fontSize: 10, lineHeight: '16px',
                                      background: `${COMMUNITY_PALETTE[cid % COMMUNITY_PALETTE.length]}16`,
                                      border: `1px solid ${COMMUNITY_PALETTE[cid % COMMUNITY_PALETTE.length]}50`,
                                      color: COMMUNITY_PALETTE[cid % COMMUNITY_PALETTE.length],
                                    }}
                                  >
                                    社区 #{cid}
                                  </Tag>
                                  {idx < arr.length - 1 && <span style={{ color: '#94a3b8', fontSize: 12 }}>→</span>}
                                </React.Fragment>
                              ))}
                            </div>
                          )}
                          <Text style={{ fontSize: 12, color: '#475569' }}>{path.path_description}</Text>
                          {path.affected_entities && path.affected_entities.length > 0 && (
                            <div style={{ marginTop: 8, overflowX: 'auto', paddingBottom: 4 }}>
                              <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minWidth: 'max-content' }}>
                                {path.affected_entities.slice(0, 12).map((entity, idx) => {
                                  const etype = inferClientEntityType(entity)
                                  const color = (NODE_TYPE_COLORS as Record<string, string>)[etype] || '#8c8c8c'
                                  const label = (NODE_TYPE_LABELS as Record<string, string>)[etype] || etype
                                  return (
                                    <React.Fragment key={entity}>
                                      {idx > 0 && <span style={{ color: '#94a3b8', fontSize: 14 }}>→</span>}
                                      <Tooltip title={`${label}: ${entity}`}>
                                        <Tag
                                          style={{
                                            fontSize: 11, borderRadius: 16, cursor: onJumpToGraph ? 'pointer' : 'default',
                                            border: `1px solid ${color}40`, background: `${color}10`, color,
                                            margin: 0, padding: '3px 9px',
                                          }}
                                          onClick={() => onJumpToGraph?.(entity, entity, etype)}
                                        >
                                          {truncateNodeName(entity, 20)}
                                        </Tag>
                                      </Tooltip>
                                    </React.Fragment>
                                  )
                                })}
                                {path.affected_entities.length > 12 && (
                                  <Text type="secondary" style={{ fontSize: 10, marginLeft: 4 }}>+{path.affected_entities.length - 12} 更多</Text>
                                )}
                              </div>
                            </div>
                          )}
                        </div>
                      ))}
                  </div>
                  {sortedPaths.length > 5 && (
                    <Button
                      type="link"
                      size="small"
                      onClick={() => setShowAllPaths(!showAllPaths)}
                      style={{ marginTop: 8, padding: 0 }}
                    >
                      {showAllPaths ? '收起，仅显示前 5 条' : `展开全部 ${sortedPaths.length} 条路径`}
                    </Button>
                  )}
                </Card>
              ) : (
                <Card
                  size="small"
                  style={{ borderRadius: 8 }}
                  title={
                    <span style={{ fontSize: 13 }}>
                      <NodeIndexOutlined style={{ marginRight: 8, color: '#f5222d' }} />
                      风险传导路径
                    </span>
                  }
                >
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      {isLoading ? '风险路径分析进行中...' : isInsufficientEvidence ? '图谱证据不足，暂未形成稳定风险传导路径。' : '未检测到风险传导路径。'}
                    </Text>
                    {(riskSubjects.length > 0 || hasCommunityResult) && (
                      <div style={{ padding: '10px 12px', borderRadius: 8, background: '#fff7e6', border: '1px solid #ffd591' }}>
                        <Text strong style={{ fontSize: 12, color: '#ad6800' }}>
                          已保留部分分析结果
                        </Text>
                        <Text style={{ display: 'block', marginTop: 4, fontSize: 12, color: '#8c6d1f' }}>
                          当前已识别 {riskSubjects.length || totalEntities} 个风险主体
                          {hasCommunityResult ? '，并完成群体/子图预览' : ''}。建议确认主体别名、补齐关联关系后重新生成路径。
                        </Text>
                      </div>
                    )}
                  </div>
                </Card>
              )}
            </div>

            {/* ═══ Section 4: 协同治理社区报告 ═══ */}
            <div id="risk-section-final-report" ref={finalReportRef}>
              <Card
                size="small"
                style={{
                  borderRadius: 8,
                  border: highlightSection === 'final-report' ? '2px solid #2855D1' : undefined,
                  transition: 'border-color 0.5s ease',
                  ...(highlightSection === 'final-report' ? { animation: 'sectionHighlight 1s ease-in-out 2' } : {}),
                }}
                title={
                  <span style={{ fontSize: 13 }}>
                    <FileTextOutlined style={{ marginRight: 8, color: '#2855D1' }} />
                    协同治理社区报告
                  </span>
                }
                extra={
                  <Space size={4} className="no-print">
                    <Tooltip title="导出 Word">
                      <Button size="small" icon={<FileWordOutlined />} onClick={handleExportWord} />
                    </Tooltip>
                  </Space>
                }
              >
                <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', flexWrap: 'wrap', gap: 12, marginBottom: 12 }}>
                  <div style={{ flex: 1, minWidth: 200 }}>
                    <Title level={5} style={{ margin: '0 0 8px', fontSize: 15 }}>
                      <ThunderboltOutlined style={{ marginRight: 8, color: '#FFC101' }} />
                      社区治理结论
                    </Title>
                    <Paragraph
                      ellipsis={{ rows: 4, expandable: true }}
                      style={{ color: '#475569', fontSize: 13, marginBottom: 0 }}
                    >
                      {report.executive_summary || fallbackExecutiveSummary}
                    </Paragraph>
                  </div>
                </div>

                {structuredReportSections.length > 0 ? (
                  <div style={{ display: 'grid', gap: 12, marginTop: 12 }}>
                    {structuredReportSections.map((section) => (
                      <div
                        key={section.id}
                        style={{
                          padding: '14px 16px',
                          background: '#f8fafc',
                          borderRadius: 8,
                          border: '1px solid #e2e8f0',
                        }}
                      >
                        <Text strong style={{ display: 'block', fontSize: 13, color: '#1e293b', marginBottom: 6 }}>
                          {section.title}
                        </Text>
                        <Paragraph style={{ color: '#475569', fontSize: 13, marginBottom: section.bullets?.length ? 8 : 0 }}>
                          {section.summary}
                        </Paragraph>
                        {section.bullets && section.bullets.length > 0 && (
                          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                            {section.bullets.map((bullet, idx) => (
                              <div key={`${section.id}-${idx}`} style={{ display: 'flex', gap: 8, alignItems: 'flex-start' }}>
                                <span style={{ color: '#2855D1', fontWeight: 700, lineHeight: '20px' }}>•</span>
                                <Text style={{ color: '#334155', fontSize: 12, lineHeight: 1.7 }}>{bullet}</Text>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                ) : report.integrated_report || report.markdown_report ? (
                  <div className="markdown-report" style={{ fontSize: 13, lineHeight: 1.75, color: '#334155', marginTop: 12, padding: '14px 16px', background: '#f8fafc', borderRadius: 8 }}>
                    <ReactMarkdown>{report.integrated_report || report.markdown_report}</ReactMarkdown>
                  </div>
                ) : (
                  <div style={{ fontSize: 13, lineHeight: 1.75, color: '#334155', marginTop: 12, padding: '14px 16px', background: '#f8fafc', borderRadius: 8, border: '1px dashed #cbd5e1' }}>
                    <Text strong style={{ display: 'block', marginBottom: 6 }}>报告正文尚未完整生成</Text>
                    <Text style={{ display: 'block', color: '#64748b' }}>
                      系统已展示当前可确认的主体、群体和部分风险证据。{partialMissingItems.length > 0 ? `待补充模块：${partialMissingItems.join('、')}。` : ''}
                    </Text>
                    <Text style={{ display: 'block', color: '#64748b', marginTop: 4 }}>
                      可先确认实体别名、补齐关联公司关系和监管/资金往来证据，再重新生成完整社区风险报告。
                    </Text>
                  </div>
                )}

                {governancePlan?.actions && governancePlan.actions.length > 0 && (
                  <div style={{ marginTop: 12 }}>
                    <Text strong style={{ fontSize: 13, display: 'block', marginBottom: 8 }}>协同处置动作</Text>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                      {governancePlan.actions.slice(0, 4).map((action, idx) => {
                        const urgency = URGENCY_TAGS[action.priority] || URGENCY_TAGS.normal;
                        return (
                          <div
                            key={idx}
                            style={{
                              display: 'flex',
                              alignItems: 'flex-start',
                              gap: 8,
                              padding: '8px 12px',
                              background: action.priority === 'urgent' ? '#fff2f0' : '#f8fafc',
                              borderRadius: 6,
                              border: action.priority === 'urgent' ? '1px solid #ffccc7' : '1px solid #e2e8f0',
                            }}
                          >
                            <span style={{ fontSize: 18, fontWeight: 700, color: urgency.color, minWidth: 24, textAlign: 'center', lineHeight: 1.2 }}>
                              {idx + 1}
                            </span>
                            <div style={{ flex: 1 }}>
                              <Text strong style={{ fontSize: 12 }}>{action.measure}</Text>
                              <Text style={{ fontSize: 11, color: '#94a3b8', display: 'block' }}>
                                {action.target} · {action.risk_issue}
                              </Text>
                              <div style={{ marginTop: 4, display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                                <Tag color={urgency.color} style={{ borderRadius: 4, fontSize: 10, margin: 0 }}>
                                  {urgency.label}
                                </Tag>
                                <Tag style={{ borderRadius: 4, fontSize: 10, margin: 0 }}>{action.department}</Tag>
                              </div>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}
              </Card>
            </div>

            {/* ═══ Error banner ═══ */}
            {error && report && (
              <Card size="small" style={{ borderRadius: 8, border: '1px solid #ffccc7' }} className="no-print">
                <Text type="danger" style={{ fontSize: 12 }}>注意: {error}</Text>
              </Card>
            )}
          </>
        )}

      </div>

      {/* ═══ Report History Drawer ═══ */}
      <Drawer
        title="历史报告"
        open={historyOpen}
        onClose={() => setHistoryOpen(false)}
        width={360}
      >
        {historyLoading ? (
          <div style={{ textAlign: 'center', padding: 40 }}>
            <Spin indicator={<LoadingOutlined spin />} />
          </div>
        ) : historyReports.length === 0 ? (
          <Empty description="暂无历史报告" image={Empty.PRESENTED_IMAGE_SIMPLE} />
        ) : (
          <List
            dataSource={historyReports}
            renderItem={(item) => (
              <List.Item
                style={{ cursor: 'pointer', padding: '10px 12px', borderRadius: 6 }}
                onClick={() => loadHistoryReport(item.report_id)}
              >
                <div style={{ width: '100%' }}>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                    <Text strong style={{ fontSize: 12 }}>{item.report_id}</Text>
                    <Tag
                      color={RISK_LEVEL_COLORS[item.overall_risk_level] || '#fa8c16'}
                      style={{ borderRadius: 4, fontSize: 10 }}
                    >
                      {RISK_LEVEL_LABELS[item.overall_risk_level] || item.overall_risk_level?.toUpperCase()}
                    </Tag>
                  </div>
                  <Text type="secondary" style={{ fontSize: 11, display: 'block' }}>
                    {item.query_summary || '-'}
                  </Text>
                  <Text type="secondary" style={{ fontSize: 10 }}>
                    {item.generated_at ? formatTimestamp(item.generated_at) : ''} · {item.subtasks_completed} 个子任务
                  </Text>
                </div>
              </List.Item>
            )}
          />
        )}
      </Drawer>

      {/* ═══ 导入黑名单确认弹窗（可剔除主体） ═══ */}
      <Modal
        title="导入黑名单确认"
        open={blacklistConfirmOpen}
        onCancel={() => setBlacklistConfirmOpen(false)}
        onOk={handleBlacklistConfirm}
        okText={`确认导入（${blacklistRows.filter((r) => !r.removed).length} 个）`}
        cancelText="取消"
        okButtonProps={{
          loading: addingToBlacklist,
          disabled: blacklistRows.filter((r) => !r.removed).length === 0,
        }}
        width={780}
        destroyOnHidden
        className="no-print"
      >
        <div style={{ marginBottom: 12 }}>
          <Text type="secondary" style={{ fontSize: 12 }}>
            将按风险路径计算等级与影响值后写入监管黑名单（相同主体自动合并更新）。共
            {blacklistRows.length} 个主体，已剔除 {blacklistRows.filter((r) => r.removed).length}{' '}
            个，将导入 {blacklistRows.filter((r) => !r.removed).length} 个；可逐行剔除不需要的主体。
          </Text>
        </div>
        <Table<BlacklistConfirmRow>
          rowKey="key"
          size="small"
          pagination={false}
          scroll={{ y: 320 }}
          dataSource={blacklistRows}
          columns={[
            {
              title: '主体',
              dataIndex: 'name',
              width: 230,
              render: (v: string, row) => (
                <Text delete={row.removed} type={row.removed ? 'secondary' : undefined}>
                  {v}
                </Text>
              ),
            },
            {
              title: '类型',
              dataIndex: 'type',
              width: 80,
              render: (v: string) => (NODE_TYPE_LABELS as Record<string, string>)[v] || v || '-',
            },
            {
              title: '风险等级',
              dataIndex: 'level',
              width: 100,
              render: (v?: string) => {
                const meta = v ? BLACKLIST_LEVEL_META[v] : undefined;
                return meta ? (
                  <Tag color={meta.color}>{meta.label}</Tag>
                ) : (
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    未匹配路径
                  </Text>
                );
              },
            },
            {
              title: '影响值',
              dataIndex: 'score',
              width: 90,
              render: (v?: number) => (v == null ? '-' : `${(v * 100).toFixed(1)}%`),
            },
            {
              title: '依据（路径描述）',
              dataIndex: 'description',
              ellipsis: true,
              render: (v?: string) => v || '-',
            },
            {
              title: '操作',
              key: 'action',
              width: 76,
              render: (_: unknown, row) => (
                <Button
                  type="link"
                  size="small"
                  style={{ padding: 0 }}
                  onClick={() => toggleBlacklistRemove(row.key)}
                >
                  {row.removed ? '恢复' : '剔除'}
                </Button>
              ),
            },
          ]}
        />
      </Modal>
    </div>
  );
});

export default RiskReportPanel;
