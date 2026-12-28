import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';
import { eventSubgraph, searchAllGraph } from '@/api/knowledgeGraph';
import { startAnalysisRun, fetchAnalysis, fetchAnalysisResults } from '@/api/governanceRun';
import type { EventRef, RelationRef } from '@/types/knowledgeGraph';
import {
  normalizeSubgraphEdges,
  normalizeSubgraphNodes,
  useAgentStore,
} from '@/pages/KnowledgeQA/store/agentStore';

export type StepKey = 'identify' | 'subgraph' | 'community' | 'transmission' | 'report';
/** 生命周期状态（cached/degraded 用 StepInfo 的 fromCache/degraded 表示，不与状态混用） */
export type StepStatus = 'pending' | 'running' | 'completed' | 'failed';
/** 一键分析运行状态 */
export type RunStatus = 'idle' | 'running' | 'completed' | 'failed';

export interface IdentifiedSubject {
  name: string;
  id: string;
  type: string;
}

export interface EventKnowledge {
  event: EventRef | null;
  entities: EventRef[];
  relations: RelationRef[];
}

export interface StepInfo {
  status: StepStatus;
  summary: string;
  error?: string;
  /** 命中缓存（展示层显示「命中缓存」） */
  fromCache?: boolean;
  /** 降级完成（展示层显示「降级完成」） */
  degraded?: boolean;
  /** 本步开始时间（毫秒时间戳，用于分析过程时间展示） */
  startedAt?: number;
  /** 本步结束时间（毫秒时间戳） */
  finishedAt?: number;
  /** 本步耗时（毫秒） */
  durationMs?: number;
}

export interface BlacklistRunInfo {
  candidateCount?: number;
  inserted?: number;
  updated?: number;
  skipped?: number;
}

const INITIAL_STEPS: Record<StepKey, StepInfo> = {
  identify: { status: 'pending', summary: '' },
  subgraph: { status: 'pending', summary: '' },
  community: { status: 'pending', summary: '' },
  transmission: { status: 'pending', summary: '' },
  report: { status: 'pending', summary: '' },
};

/** 合并步骤状态补丁，并自动维护计时字段（开始时间/结束时间/耗时）。 */
function mergeStepInfo(prev: StepInfo, patch: Partial<StepInfo>): StepInfo {
  const next: StepInfo = { ...prev, ...patch };
  const now = Date.now();
  if (patch.status === 'running' && prev.status !== 'running') {
    // 新一轮执行：重置计时
    next.startedAt = patch.startedAt ?? now;
    next.finishedAt = undefined;
    next.durationMs = undefined;
  } else if (patch.status === 'running' && !next.startedAt) {
    // 旧数据补记开始时间（如刷新后从服务端恢复的进行中步骤）
    next.startedAt = now;
  } else if (
    (patch.status === 'completed' || patch.status === 'failed') &&
    prev.status !== patch.status
  ) {
    next.finishedAt = patch.finishedAt ?? now;
    if (next.startedAt) {
      next.durationMs = next.finishedAt - next.startedAt;
    }
  }
  return next;
}

/**
 * 服务端步骤状态 → 前端补丁。
 * 服务端计时（startedAt/finishedAt/durationMs）为权威数据：存在时覆盖本地，
 * 缺失时不动本地（避免清掉运行时已记录的计时）。
 */
function serverStepPatch(s: any): Partial<StepInfo> | null {
  const SERVER_TO_FRONT_STATUS: Record<string, StepStatus> = {
    success: 'completed',
    completed: 'completed',
    failed: 'failed',
    running: 'running',
  };
  const status = s?.status ? SERVER_TO_FRONT_STATUS[s.status] : undefined;
  if (!status) return null;
  const patch: Partial<StepInfo> = {
    status,
    fromCache: s.cached === true,
    degraded: s.degraded === true,
  };
  if (typeof s.summary === 'string' && s.summary) patch.summary = s.summary;
  if (typeof s.startedAt === 'number') patch.startedAt = s.startedAt;
  if (typeof s.finishedAt === 'number') patch.finishedAt = s.finishedAt;
  if (typeof s.durationMs === 'number') patch.durationMs = s.durationMs;
  return patch;
}

/** Step0 → Step4 的执行顺序（步骤条展示用） */
export const STEP_ORDER: StepKey[] = ['identify', 'subgraph', 'community', 'transmission', 'report'];

/**
 * 单步重跑失效规则（依赖关系：subgraph → {community, transmission} → report）：
 * - 重跑证据子图：群体发现/风险传导/治理报告全部失效
 * - 重跑群体发现：风险传导保留，仅治理报告失效
 * - 重跑风险传导：群体发现保留，仅治理报告失效
 * - 重跑治理报告：只重新生成报告
 */
export const DOWNSTREAM_OF: Record<StepKey, StepKey[]> = {
  identify: ['subgraph', 'community', 'transmission', 'report'],
  subgraph: ['community', 'transmission', 'report'],
  community: ['report'],
  transmission: ['report'],
  report: [],
};

interface GovernanceStepState {
  steps: Record<StepKey, StepInfo>;
  currentStep: StepKey;
  identifiedSubjects: IdentifiedSubject[];
  identifiedEvents: string[];
  eventKnowledge: EventKnowledge;
  selectedSubjectNames: string[];
  selectedSubjectIds: string[];
  uploading: boolean;
  /** 后端分析运行 ID（刷新后向后端恢复真实状态） */
  analysisId: string | null;
  /** 一键分析运行 ID（SSE 订阅键） */
  runId: string | null;
  /** 一键分析运行状态 */
  runStatus: RunStatus;
  /** 一键分析开始时间（毫秒时间戳，展示总用时） */
  runStartedAt: number | null;
  /** 一键分析结束时间（毫秒时间戳） */
  runFinishedAt: number | null;
  /** 黑名单同步结果（轻提示用） */
  blacklistInfo: BlacklistRunInfo | null;
  /** 关联监管任务 ID（?taskId= 入口，闭环名单→抽样→任务→协同监管） */
  taskId: number | null;
  taskNo: string | null;
  source: string;
  identifySummary: string;
  /** 图谱导入结果摘要（识别完成后自动把主体/事件等导入图谱） */
  kgImportSummary: string;
  /** 持久化时间戳（>24h 视为过期，需重新分析） */
  savedAt: number;
  /** 恢复校验标记：历史状态失效 */
  restoredInvalid: boolean;
  restoredMessage: string;
  setCurrentStep: (step: StepKey) => void;
  patchStep: (key: StepKey, patch: Partial<StepInfo>) => void;
  invalidateFrom: (key: StepKey) => void;
  resetAll: () => void;
  setSelectedSubjects: (subjects: IdentifiedSubject[]) => void;
  uploadAndIdentify: (files: File[]) => Promise<void>;
  runStep: (key: StepKey) => Promise<void>;
  /** 刷新后从后端恢复真实运行状态 */
  restoreFromServer: () => Promise<void>;
  /** 从监管任务入口初始化：拉任务详情 → 预填主体 + 绑定 taskId */
  initFromTask: (taskId: number) => Promise<void>;
  /** 一键分析：POST run → 记录 runId（SSE 订阅由页面组件管理） */
  startAutoRun: (force: boolean) => Promise<void>;
  /** 消费一条 SSE 事件 → 驱动步骤状态 */
  applyRunEvent: (event: any) => void;
  /** 一键分析结束（SSE 收到 analysis.completed/failed 后调用，含 GET analysis 恢复） */
  settleAutoRun: (status: RunStatus) => Promise<void>;
}

/** 轻量持久化步骤（只存状态、摘要与计时，不存大数据） */
function pickLightSteps(steps: Record<StepKey, StepInfo>) {
  const light: Record<
    string,
    Pick<StepInfo, 'status' | 'summary' | 'startedAt' | 'finishedAt' | 'durationMs'>
  > = {};
  for (const k of STEP_ORDER) {
    const s = steps[k];
    light[k] = {
      status: s.status,
      summary: s.summary,
      startedAt: s.startedAt,
      finishedAt: s.finishedAt,
      durationMs: s.durationMs,
    };
  }
  return light;
}

/**
 * 一键分析产物 → 前端面板回填：
 * 把后端 run 的 subgraph/community/transmission/report 写入 agentStore，
 * 使一键模式下四个结果面板同样有内容展示（无需手动重跑）。
 */
function restorePanelsFromResults(results: any) {
  if (!results || typeof results !== 'object') return;
  const sub = results.subgraph || {};
  const rawNodes = Array.isArray(sub.nodes) ? sub.nodes : [];
  const rawEdges = Array.isArray(sub.edges) ? sub.edges : [];
  if (rawNodes.length || rawEdges.length) {
    useAgentStore.setState({
      currentSubgraph: {
        nodes: normalizeSubgraphNodes(rawNodes),
        edges: normalizeSubgraphEdges(rawEdges),
        paths: [],
      } as any,
    });
  }

  const comm = results.community;
  if (comm && Array.isArray(comm.communities)) {
    // 从产物重建社区视图（成员/角色/跨群体桥接），与手动模式 fetchCommunityDiscovery 结构一致
    const nodeIdName = new Map<string, string>();
    const nodeIdType = new Map<string, string>();
    for (const n of rawNodes as any[]) {
      const id = String(n?.id ?? '');
      const name = String(n?.properties?.name ?? n?.name ?? '');
      const type = String(n?.type ?? (n?.labels?.[0] ?? ''));
      if (!id) continue;
      nodeIdName.set(id, name || id);
      nodeIdType.set(id, type);
    }
    const adj = new Map<string, Set<string>>();
    const addAdj = (a: string, b: string) => {
      if (!a || !b || a === b) return;
      if (!adj.has(a)) adj.set(a, new Set());
      adj.get(a)!.add(b);
    };
    for (const e of rawEdges as any[]) {
      addAdj(String(e?.source ?? e?.start ?? ''), String(e?.target ?? e?.end ?? ''));
      addAdj(String(e?.target ?? e?.end ?? ''), String(e?.source ?? e?.start ?? ''));
    }

    const memberIdToComm = new Map<string, number>();
    const communities = comm.communities.map((c: any, idx: number) => {
      const cid = Number(c?.community_id ?? c?.communityId ?? idx);
      const members = (Array.isArray(c?.members) ? c.members : []).map((m: any) => {
        const mid = String(m?.id ?? '');
        memberIdToComm.set(mid, cid);
        return {
          id: mid,
          name: String(m?.name ?? nodeIdName.get(mid) ?? mid),
          type: String(m?.type ?? nodeIdType.get(mid) ?? ''),
          role: 'member',
          degree: adj.get(mid)?.size ?? 0,
          internalDegree: 0,
          externalDegree: 0,
          riskLevel: 'low',
        };
      });
      return {
        communityId: cid,
        size: c?.size ?? members.length,
        density: 0,
        internalEdges: 0,
        labelDistribution: {},
        dominantLayer: '',
        members,
        coreNodes: [],
        bridgeNodes: [],
        topEntities: members.slice(0, 5),
        memberIds: members.map((m: any) => m.id),
      };
    });

    // 跨群体边 → 桥接角色计数 + entityCommunityMap
    const entityCommunityMap: Record<string, any> = {};
    const bridgeCount = new Map<number, number>();
    memberIdToComm.forEach((cid, id) => {
      entityCommunityMap[id] = {
        id,
        name: nodeIdName.get(id) || id,
        type: nodeIdType.get(id) || '',
        communityId: cid,
        role: 'member',
        isSeed: (results.seedNames || []).includes(nodeIdName.get(id) || ''),
        riskLevel: 'low',
      };
    });
    for (const e of rawEdges as any[]) {
      const s = String(e?.source ?? e?.start ?? '');
      const t = String(e?.target ?? e?.end ?? '');
      const cs = memberIdToComm.get(s);
      const ct = memberIdToComm.get(t);
      if (cs !== undefined && ct !== undefined && cs !== ct) {
        bridgeCount.set(cs, (bridgeCount.get(cs) || 0) + 1);
        bridgeCount.set(ct, (bridgeCount.get(ct) || 0) + 1);
        if (entityCommunityMap[s]) entityCommunityMap[s].role = 'bridge';
        if (entityCommunityMap[t]) entityCommunityMap[t].role = 'bridge';
      }
    }
    // 桥接计数回填卡片
    const bridgeNodesByComm = new Map<number, any[]>();
    Object.values(entityCommunityMap).forEach((m: any) => {
      if (m.role === 'bridge') {
        if (!bridgeNodesByComm.has(m.communityId)) bridgeNodesByComm.set(m.communityId, []);
        bridgeNodesByComm.get(m.communityId)!.push(m);
      }
    });
    communities.forEach((c: any) => {
      c.bridgeNodes = bridgeNodesByComm.get(c.communityId) || [];
    });

    useAgentStore.setState({
      communityDiscoveryData: {
        communities,
        connectedSubgraph: { nodes: rawNodes, edges: rawEdges },
        entityCommunityMap,
        seedNodes: (results.seedNames || []).map((n: string) => ({
          id: '',
          name: n,
          type: 'COMPANY',
        })),
        summary: {
          communityCount: communities.length,
          nodeCount: rawNodes.length,
          edgeCount: rawEdges.length,
        },
        selectedMethod: 'auto',
      } as any,
    });
  }

  const trans = results.transmission;
  if (trans && Array.isArray(trans.paths)) {
    useAgentStore.setState({
      riskTransmission: {
        algorithm: 'risk_path_enumeration',
        paths: trans.paths || [],
        nodes: trans.nodes || [],
        edges: trans.edges || [],
        rounds: trans.rounds || [],
        summary: trans.summary || { pathCount: (trans.paths || []).length },
        warnings: trans.warnings || [],
      } as any,
    });
  }

  const rep = results.report;
  if (rep && (rep.reportId || rep.report_id || rep.executiveSummary || rep.executive_summary)) {
    const subject =
      rep.subject ?? (results.seedNames?.[0] ? { name: results.seedNames[0] } : undefined);
    // 群体结果 → RiskReport.community_info（报告「群体发现」板块的群体列表/规模分布图数据源）
    const communityInfo =
      comm && Array.isArray(comm.communities)
        ? {
            communities: comm.communities.map((c: any) => ({
              community_id: c?.community_id ?? c?.communityId,
              size: c?.size ?? (Array.isArray(c?.members) ? c.members.length : 0),
              members: (Array.isArray(c?.members) ? c.members : []).map((m: any) => ({
                id: String(m?.id ?? ''),
                name: String(m?.name ?? ''),
                type: String(m?.type ?? ''),
              })),
            })),
            algorithm: 'auto',
          }
        : undefined;
    // 统一为 RiskReport（snake_case）供 RiskReportPanel 模板渲染
    useAgentStore.setState({
      riskReport: {
        ...rep,
        report_id: rep.reportId || rep.report_id,
        generated_at: rep.generatedAt || rep.generated_at,
        executive_summary: rep.executive_summary || rep.executiveSummary || rep.query_summary || '',
        overall_risk_level: String(rep.overall_risk_level || rep.riskLevel || 'medium').toLowerCase(),
        risk_paths: Array.isArray(rep.risk_paths) ? rep.risk_paths : [],
        anomaly_findings: Array.isArray(rep.anomaly_findings) ? rep.anomaly_findings : [],
        compliance_matches: Array.isArray(rep.compliance_matches) ? rep.compliance_matches : [],
        recommendations: (rep.recommendations || []).map((r: any) =>
          typeof r === 'string'
            ? (() => {
                try {
                  return JSON.parse(r);
                } catch {
                  return { action: r, department: '-', urgency: 'normal', reasoning: '' };
                }
              })()
            : r,
        ),
        markdown_report: rep.markdown_report || rep.integrated_report || '',
        subtasks_completed: 5,
        subgraph_summary: rep.subgraph_summary || {
          node_count: rawNodes.length,
          edge_count: rawEdges.length,
        },
        ...(communityInfo ? { community_info: communityInfo } : {}),
        ...(subject ? { subject } : {}),
      } as any,
    });
  }
}

/** 产物 → 步骤状态校正（SSE 断流时后端中间步骤不落库，产物是权威依据） */
function buildStepsFromResults(results: any): Partial<Record<StepKey, StepInfo>> {
  const patch: Partial<Record<StepKey, StepInfo>> = {};
  const subNodes = results?.subgraph?.nodes;
  if (Array.isArray(subNodes) && subNodes.length > 0) {
    patch.subgraph = {
      status: 'completed',
      summary: `证据子图：${subNodes.length} 个节点、${results.subgraph?.edges?.length ?? 0} 条关系`,
    };
  }
  const comms = results?.community?.communities;
  if (Array.isArray(comms)) {
    patch.community = {
      status: 'completed',
      summary: `群体发现：${comms.length} 个风险群体`,
    };
  }
  if (Array.isArray(results?.transmission?.paths)) {
    patch.transmission = {
      status: 'completed',
      summary: `风险传导：${results.transmission.paths.length} 条风险路径`,
    };
  }
  if (results?.report?.reportId || results?.report?.report_id || results?.report?.executive_summary) {
    patch.report = { status: 'completed', summary: '治理报告已生成' };
  }
  return patch;
}

/** 持久化状态超过 24h 视为失效 */
const SESSION_MAX_AGE_MS = 24 * 60 * 60 * 1000;

/** 轮询流水线状态直到 idle / failed / 超时 */
async function waitPipelineIdle(timeoutMs: number, intervalMs: number): Promise<string> {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const res = await fetch('/api/v1/pipeline/status');
      const data = await res.json();
      if (data.status === 'idle') return 'idle';
      if (data.current_run?.status === 'failed') return 'failed';
    } catch {
      // 忽略单次轮询错误，继续
    }
    await new Promise((r) => setTimeout(r, intervalMs));
  }
  return 'timeout';
}

/** 从 pipeline/entities 响应中解析主体、事件与关系，产出结构化事件知识 */
function extractIdentified(entData: any): {
  subjects: IdentifiedSubject[];
  events: string[];
  eventKnowledge: EventKnowledge;
} {
  const stages: Record<string, any> = entData?.data?.stages || {};
  const subjects: IdentifiedSubject[] = [];
  const events = new Set<string>();
  const entities: EventRef[] = [];
  const relations: RelationRef[] = [];
  let eventRef: EventRef | null = null;

  for (const stageName of Object.keys(stages)) {
    const stage = stages[stageName] || {};
    const ents: any[] = stage.entities || [];
    for (const e of ents) {
      const name = String(e.mention || e.name || e.canonical_name || '').trim();
      if (!name) continue;
      const id = String(e.kgNodeId || e.kg_node_id || e.id || '').trim();
      const type = String(
        e.entityType || e.entity_type || e.type || e.label || '',
      ).toUpperCase();
      const ref: EventRef = { name, type, id: id || undefined };
      // 事件类型判定：EVENT / RiskEvent / 风险事件 / 违规事件 / 行政处罚事件等
      const isEventType =
        type.includes('EVENT') || type.includes('事件') || type.includes('CASE');
      if (isEventType && type !== 'CASE_NUMBER') {
        events.add(name);
        if (!eventRef) eventRef = ref;
      } else {
        const exists = subjects.some((s) => s.name === name);
        if (!exists) subjects.push({ name, id, type });
        entities.push(ref);
      }
    }
    // 关系（后端 A1 已从 _entities 中拆出 relationship 项）
    const rels: any[] = stage.relations || [];
    for (const r of rels) {
      relations.push({
        source: String(r.source || '').trim(),
        target: String(r.target || '').trim(),
        relation: String(r.relation || 'RELATED_TO'),
        sourceId: r.sourceId || undefined,
        targetId: r.targetId || undefined,
      });
    }
  }

  const dedupedEntities = entities.filter(
    (e, idx) => entities.findIndex((x) => x.name === e.name) === idx,
  );

  return {
    subjects,
    events: Array.from(events),
    eventKnowledge: { event: eventRef, entities: dedupedEntities, relations },
  };
}

/** 创建后端分析运行，返回 analysisId；失败返回 null（不阻塞前端流程） */
async function createServerAnalysis(
  source: string,
  dataVersion: number = 1,
  taskId: number | null = null,
): Promise<string | null> {
  try {
    const res = await fetch('/api/v1/governance/analyses', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source, workspace: 'default', dataVersion, taskId }),
    });
    const data = await res.json().catch(() => ({}));
    return data?.data?.analysisId || data?.analysisId || null;
  } catch {
    return null;
  }
}

/** 同步步骤状态到后端分析运行（失败静默，不影响前端） */
async function patchServerAnalysis(
  analysisId: string,
  patch: {
    stage?: string;
    status?: string;
    step?: string;
    stepPatch?: Record<string, unknown>;
    resultRef?: string;
    taskId?: number | null;
    subgraphRef?: string;
    subgraphHash?: string;
    evidencePackage?: Record<string, unknown>;
    communityResult?: Record<string, unknown>;
    transmissionResult?: Record<string, unknown>;
  },
): Promise<void> {
  if (!analysisId) return;
  try {
    await fetch(`/api/v1/governance/analyses/${analysisId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    });
  } catch {
    // 静默失败：后端状态下次成功时再同步
  }
}

/** 保存证据子图快照（Redis 全量 + MySQL 摘要），供后续合规评价消费 */
async function saveEvidencePackage(
  analysisId: string,
  nodes: any[],
  edges: any[],
  riskPaths: any[],
): Promise<void> {
  if (!analysisId) return;
  try {
    await fetch(`/api/v1/governance/analyses/${analysisId}/evidence-package`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ nodes, edges, riskPaths }),
    });
  } catch {
    // 静默失败：快照缺失时 evaluate 会返回「证据包未产出」
  }
}

export const useGovernanceStepStore = create<GovernanceStepState>()(
  persist(
    (set, get) => ({
      steps: INITIAL_STEPS,
      currentStep: 'identify',
      identifiedSubjects: [],
      identifiedEvents: [],
      eventKnowledge: { event: null, entities: [], relations: [] },
      selectedSubjectNames: [],
      selectedSubjectIds: [],
      uploading: false,
      analysisId: null,
      runId: null,
      runStatus: 'idle',
      runStartedAt: null,
      runFinishedAt: null,
      blacklistInfo: null,
      taskId: null,
      taskNo: null,
      source: 'uploaded_docs',
      identifySummary: '',
      kgImportSummary: '',
      savedAt: 0,
      restoredInvalid: false,
      restoredMessage: '',

      setCurrentStep: (step) => set({ currentStep: step }),

  patchStep: (key, patch) =>
    set((state) => ({
      steps: { ...state.steps, [key]: mergeStepInfo(state.steps[key], patch) },
    })),

  invalidateFrom: (key) => {
    set((state) => {
      const steps = { ...state.steps };
      for (const k of DOWNSTREAM_OF[key]) {
        steps[k] = { status: 'pending', summary: '' };
      }
      return { steps };
    });
  },

  resetAll: () =>
    set({
      steps: INITIAL_STEPS,
      currentStep: 'identify',
      identifiedSubjects: [],
      identifiedEvents: [],
      eventKnowledge: { event: null, entities: [], relations: [] },
      selectedSubjectNames: [],
      selectedSubjectIds: [],
      uploading: false,
      analysisId: null,
      runId: null,
      runStatus: 'idle',
      runStartedAt: null,
      runFinishedAt: null,
      blacklistInfo: null,
      taskId: null,
      taskNo: null,
      identifySummary: '',
      savedAt: Date.now(),
      restoredInvalid: false,
      restoredMessage: '',
    }),

  setSelectedSubjects: (subjects) =>
    set({
      selectedSubjectNames: subjects.map((s) => s.name),
      selectedSubjectIds: subjects.map((s) => s.id).filter(Boolean),
    }),

  /** Step 0：上传风险事件文件 → Dify 管线识别主体与事件 */
  uploadAndIdentify: async (files) => {
    const { patchStep, invalidateFrom, source, taskId } = get();
    invalidateFrom('identify');
    set({ uploading: true, kgImportSummary: '' });
    patchStep('identify', { status: 'running', summary: '正在上传风险事件文件...' });
    try {
      const form = new FormData();
      files.forEach((f) => form.append('files', f));
      const upRes = await fetch(
        '/api/v1/pipeline/uploads?source=uploaded_docs&clear_existing=true',
        { method: 'POST', body: form },
      );
      const upData = await upRes.json().catch(() => ({}));
      if (!upRes.ok || !upData.success) {
        throw new Error(upData.detail || upData.message || '上传文件失败');
      }

      // 上传成功 → 数据版本 +1，创建新的后端分析运行（旧运行不再复用）
      const dataVersion = Number(upData?.dataVersion || 1);
      const analysisId = await createServerAnalysis(source, dataVersion, taskId);
      // 新分析：清掉上一轮运行的残留展示（总耗时/黑名单提示等）
      set({
        analysisId,
        runId: null,
        runStatus: 'idle',
        runStartedAt: null,
        runFinishedAt: null,
        blacklistInfo: null,
        savedAt: Date.now(),
      });
      if (analysisId && taskId != null) {
        patchServerAnalysis(analysisId, { taskId });
      }

      patchStep('identify', {
        status: 'running',
        summary: `已上传 ${files.length} 个文件，启动 Dify 识别管线...`,
      });

      const runRes = await fetch(
        '/api/v1/pipeline/run?source=uploaded_docs&end_stage=resolve',
        { method: 'POST' },
      );
      const runData = await runRes.json().catch(() => ({}));

      const pollResult = await waitPipelineIdle(15 * 60 * 1000, 5000);
      if (pollResult === 'failed') {
        throw new Error('Dify 识别管线执行失败');
      }
      if (pollResult === 'timeout') {
        throw new Error('Dify 识别管线执行超时（15 分钟）');
      }

      const entRes = await fetch('/api/v1/pipeline/entities/uploaded_docs');
      const entData = await entRes.json();
      const { subjects, events, eventKnowledge } = extractIdentified(entData);
      const summary = `识别主体 ${subjects.length} 个、风险事件 ${events.length} 个`;
      set({
        identifiedSubjects: subjects,
        identifiedEvents: events,
        eventKnowledge,
        selectedSubjectNames: subjects.map((s) => s.name),
        selectedSubjectIds: subjects.map((s) => s.id).filter(Boolean),
        identifySummary: summary,
        savedAt: Date.now(),
      });
      patchStep('identify', { status: 'completed', summary });
      if (analysisId) {
        patchServerAnalysis(analysisId, {
          stage: 'identify',
          status: 'completed',
          step: 'identify',
          stepPatch: { status: 'success', summary, cached: false },
        });
      }

      // 全部抽取结果（主体/事件/时间等）导入图谱：已对齐节点复用，未对齐按类型新建（幂等）。
      // 该调用较慢（逐节点对齐查询），不阻塞识别完成态：先占位，完成后回填结果。
      set({ kgImportSummary: '正在导入图谱…', savedAt: Date.now() });
      fetch(`/api/v1/pipeline/import-knowledge?source=${encodeURIComponent(source)}`, {
        method: 'POST',
      })
        .then(async (impRes) => {
          const impBody = await impRes.json().catch(() => ({}));
          const imp = impBody?.data ?? {};
          if (impRes.ok && impBody?.success !== false) {
            set({
              kgImportSummary: `已导入图谱：对齐 ${imp.resolvedCount ?? 0}、新增 ${
                imp.createdCount ?? 0
              } 个节点，${imp.relationCount ?? 0} 条关系`,
              savedAt: Date.now(),
            });
          } else {
            set({
              kgImportSummary: `图谱导入失败：${impBody?.detail || impBody?.message || impRes.status}`,
            });
          }
        })
        .catch((err: any) => {
          set({ kgImportSummary: `图谱导入失败：${err?.message || err}` });
        });
    } catch (err: any) {
      patchStep('identify', {
        status: 'failed',
        summary: '风险事件识别失败',
        error: err?.message || String(err),
      });
      const aid = get().analysisId;
      if (aid) {
        patchServerAnalysis(aid, { status: 'failed', step: 'identify', stepPatch: { status: 'failed' } });
      }
    } finally {
      set({ uploading: false });
    }
  },

  /** 按步骤执行分析：Step1 证据子图 → Step4 治理报告 */
  runStep: async (key) => {
    const { patchStep, invalidateFrom, selectedSubjectNames, selectedSubjectIds, eventKnowledge } =
      get();
    const agent = useAgentStore.getState();

    if (key !== 'identify') invalidateFrom(key);
    patchStep(key, { status: 'running', summary: '执行中...' });

    try {
      if (key === 'identify') {
        // Step 0 由上传触发，这里不直接执行
        patchStep('identify', { status: 'pending', summary: '请上传风险事件文件' });
        return;
      }

      // 事件驱动路径：有结构化事件知识即可构建证据子图；
      // 其余步骤仍依赖已识别/已选中的主体。
      const hasEventContext =
        eventKnowledge.event != null || eventKnowledge.entities.length > 0;
      if (selectedSubjectNames.length === 0 && !hasEventContext) {
        throw new Error('请先上传风险事件文件完成主体识别，或手动选择主体');
      }

      if (key === 'subgraph') {
        let resp: any;
        if (hasEventContext) {
          // 事件驱动证据子图：融合事件知识 + evidence_first 证据闭包
          resp = await eventSubgraph({
            event: eventKnowledge.event ?? undefined,
            entities: eventKnowledge.entities,
            relations: eventKnowledge.relations,
            depth: 3,
          });
        } else {
          // 兜底：手动输入主体（无事件上下文）时退化为通用检索
          resp = await searchAllGraph({ query: selectedSubjectNames[0] });
        }
        if (!resp.success) throw new Error(resp.error || resp.message || '证据子图构建失败');
        const subgraph = {
          nodes: normalizeSubgraphNodes(resp.nodes || []),
          edges: normalizeSubgraphEdges(resp.edges || []),
          paths: [] as any[],
        };
        useAgentStore.setState({ currentSubgraph: subgraph as any, activeRightPanel: 'graph' });
        const sSummary = `证据子图：${subgraph.nodes.length} 个节点、${subgraph.edges.length} 条关系`;
        patchStep('subgraph', { status: 'completed', summary: sSummary, fromCache: (resp as any)?.fromCache === true });
        const aid0 = get().analysisId;
        if (aid0) {
          patchServerAnalysis(aid0, {
            stage: 'subgraph',
            step: 'subgraph',
            stepPatch: { status: 'success', summary: sSummary, cached: (resp as any)?.fromCache === true },
          });
        }
      }

      if (key === 'community') {
        await agent.fetchCommunityDiscovery(selectedSubjectNames, selectedSubjectIds, 3);
        const err = useAgentStore.getState().communityDiscoveryError;
        if (err) throw new Error(err);
        const data = useAgentStore.getState().communityDiscoveryData;
        const count = (data as any)?.summary?.communityCount ?? 0;
        const cSummary = `群体发现：${count} 个风险群体`;
        patchStep('community', { status: 'completed', summary: cSummary });
        const aid1 = get().analysisId;
        if (aid1) {
          patchServerAnalysis(aid1, {
            stage: 'community',
            step: 'community',
            stepPatch: { status: 'success', summary: cSummary, cached: false },
          });
        }
      }

      if (key === 'transmission') {
        // 用原生 fetch（无 120s 超时限制）：risk-paths 后端分析耗时可能超过 2 分钟
        const resp = await fetch('/api/v1/governance/risk-paths', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            seedNames: selectedSubjectNames,
            seedIds: selectedSubjectIds,
            maxHop: 3,
            maxPathLength: 4,
            method: 'auto',
            communityMode: 'expanded',
            includeCommunityDiscovery: false,
            includeCommunityPath: false,
            includeNodePath: true,
            riskRelationWhitelist: [],
            subgraphPathLimit: 5000,
            riskPathLimit: 20,
            maxBranchPerNode: 20,
            minRiskScore: 50,
            responseMode: 'full',
          }),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok && !data.success) {
          throw new Error(data.error || data.detail || `风险传导接口失败（HTTP ${resp.status}）`);
        }
        const transmission = data.riskTransmission ?? {
          algorithm: 'risk_path_enumeration',
          paths: (data.riskPaths || []).map((p: any) => ({
            path_id: p.pathId,
            risk_level: p.riskLevel,
            affected_entities: p.affectedEntities || [],
            node_ids: p.nodeIds,
            edge_ids: p.edgeIds,
            path_description: p.pathDescription || '',
            confidence: p.confidence || p.score || 0,
          })),
          nodes: data.subgraphNodes || [],
          edges: data.subgraphEdges || [],
          rounds: [],
          summary: {
            roundCount: 1,
            pathCount: data.summary?.riskPathCount || 0,
            activatedEntityCount: data.summary?.nodeCount || 0,
          },
          warnings: data.warnings || [],
        };
        useAgentStore.setState({
          riskTransmission: transmission as any,
          activeRightPanel: 'transmission',
        });
        const paths =
          (transmission as any)?.paths?.length ?? (transmission as any)?.summary?.pathCount ?? 0;
        const tSummary = `风险传导：${paths} 条风险路径`;
        patchStep('transmission', { status: 'completed', summary: tSummary });
        const aid2 = get().analysisId;
        if (aid2) {
          patchServerAnalysis(aid2, {
            stage: 'transmission',
            step: 'transmission',
            stepPatch: { status: 'success', summary: tSummary, cached: false },
          });
          // 证据子图快照（一次构建，三处消费）：Redis 全量 + MySQL 摘要，供合规评价消费
          saveEvidencePackage(
            aid2,
            data.subgraphNodes || [],
            data.subgraphEdges || [],
            data.riskPaths || [],
          );
        }
      }

      if (key === 'report') {
        const communityData = useAgentStore.getState().communityDiscoveryData;
        const transData = useAgentStore.getState().riskTransmission;
        const resp = await fetch('/api/v1/governance/compliance-report', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            seedNames: selectedSubjectNames,
            seedIds: selectedSubjectIds,
            maxHop: 3,
            communityDiscovery: communityData,
            riskPaths: transData,
            // 完整模式：返回 compat 结构（executive_summary / markdown_report /
            // report_sections / risk_paths / compliance_matches），供报告面板按模板渲染。
            // summary 模式只返回裁剪字段（camelCase），会导致"部分结果/正文未生成"。
            responseMode: 'full',
          }),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok && !data.success && !data.report_id && !data.executiveSummary) {
          throw new Error(data.error || data.detail || data.message || '治理报告生成失败');
        }
        useAgentStore.setState({ riskReport: data as any, activeRightPanel: 'risk' });
        const level =
          (data as any)?.risk_level ??
          (data as any)?.riskLevel ??
          (data as any)?.overall_risk_level ??
          (data as any)?.compliance?.riskLevel ??
          '';
        const rSummary = `治理报告已生成${level ? `（风险等级：${level}）` : ''}`;
        patchStep('report', { status: 'completed', summary: rSummary });
        const aid3 = get().analysisId;
        if (aid3) {
          patchServerAnalysis(aid3, {
            stage: 'report',
            status: 'completed',
            step: 'report',
            stepPatch: { status: 'success', summary: rSummary, cached: false },
            resultRef: (data as any)?.report_id || '',
          });
        }
      }
    } catch (err: any) {
      patchStep(key, {
        status: 'failed',
        summary: '执行失败',
        error: err?.message || String(err),
      });
    }
  },
  /** 刷新后从后端恢复真实运行状态（analysisId → GET /analyses/{id}） */
  restoreFromServer: async () => {
    const { analysisId } = get();
    if (!analysisId) return;
    try {
      const res = await fetch(`/api/v1/governance/analyses/${analysisId}`);
      if (!res.ok) {
        if (res.status === 404) {
          // 后端无此运行记录（如数据库重建）：标记失效
          set({
            restoredInvalid: true,
            restoredMessage: '历史分析状态已失效，需要重新分析',
            analysisId: null,
          });
        }
        return;
      }
      const data = await res.json().catch(() => ({}));
      const run = data?.data;
      if (!run || !run.steps) return;
      set((state) => {
        const steps = { ...state.steps };
        for (const k of STEP_ORDER) {
          const s = run.steps[k];
          const patch = s ? serverStepPatch(s) : null;
          if (patch) {
            // 用 mergeStepInfo 保留本地已有计时；服务端计时存在时直接采用
            steps[k] = mergeStepInfo(steps[k], patch);
          }
        }
        // 后端运行状态是权威真相：刷新/断线后按它恢复 runStatus
        const RUN_STATUS_MAP: Record<string, RunStatus> = {
          running: 'running',
          completed: 'completed',
          failed: 'failed',
        };
        const patch: Record<string, unknown> = {
          steps,
          restoredInvalid: false,
          restoredMessage: '',
          savedAt: Date.now(),
        };
        if (run.status && RUN_STATUS_MAP[run.status]) {
          patch.runStatus = RUN_STATUS_MAP[run.status];
        }
        return patch;
      });
      // 面板回填（刷新 / 断线恢复后按产物缓存恢复四个结果面板）
      const results = await fetchAnalysisResults(analysisId);
      restorePanelsFromResults(results);
      if (results) {
        set((state) => {
          // 合并产物推导的步骤状态（mergeStepInfo 保留本地已持久化的计时字段）；
          // 补记完成时间时钳制到运行结束时间，避免把断线/停机时段计入步骤耗时
          const steps = { ...state.steps };
          const built = buildStepsFromResults(results) as Record<string, Partial<StepInfo>>;
          const runEnd = state.runFinishedAt ?? Date.now();
          for (const k of STEP_ORDER) {
            if (built[k]) {
              steps[k] = mergeStepInfo(steps[k], { ...built[k], finishedAt: runEnd });
            }
          }
          return { steps, savedAt: Date.now() };
        });
      }
    } catch {
      // 网络错误静默：保留本地快照
    }
  },
  /** 从监管任务入口初始化：拉任务详情 → 预填主体 + 绑定 taskId + 创建分析运行 */
  initFromTask: async (taskId) => {
    const { patchStep } = get();
    set({ taskId, taskNo: null });
    try {
      const res = await fetch(`/api/v1/governance/tasks/${taskId}`);
      if (!res.ok) {
        set({ restoredInvalid: true, restoredMessage: '监管任务不存在或已失效' });
        return;
      }
      const data = await res.json().catch(() => ({}));
      const task = data?.data ?? data ?? {};
      const name = String(task?.subject_name || task?.subjectName || '').trim();
      const sid = String(task?.subject_id || task?.subjectId || '').trim();
      const taskNo = String(task?.task_no || task?.taskNo || '').trim() || null;

      if (name) {
        const subject: IdentifiedSubject = { name, id: sid, type: 'COMPANY' };
        set({
          taskNo,
          identifiedSubjects: [subject],
          identifiedEvents: [],
          selectedSubjectNames: [name],
          selectedSubjectIds: sid ? [sid] : [],
          identifySummary: `监管任务主体：${name}`,
        });
        patchStep('identify', {
          status: 'completed',
          summary: `监管任务主体：${name}${taskNo ? `（${taskNo}）` : ''}`,
        });
      }

      // 绑定后端分析运行（taskId → analysis），供证据包与合规评价消费
      const analysisId = await createServerAnalysis('supervision_task', 1, taskId);
      if (analysisId) {
        set({ analysisId, savedAt: Date.now() });
      }
    } catch {
      set({ restoredInvalid: true, restoredMessage: '监管任务加载失败' });
    }
  },
  /** 一键分析：POST run（立即返回 runId）；SSE 订阅由页面组件管理 */
  startAutoRun: async (force) => {
    const state = get();
    // 前置检查：无识别结果时提示（手动主体 id 可能为空，只要求名称）
    if (!state.selectedSubjectNames.length) {
      throw new Error('请先完成风险事件识别');
    }
    if (!state.analysisId) {
      // 手动模式结果未持久化到后端时，先补建分析记录
      const analysisId = await createServerAnalysis(state.source, 1, state.taskId ?? null);
      if (!analysisId) throw new Error('分析运行创建失败，请稍后重试');
      set({ analysisId, savedAt: Date.now() });
    }
    const { analysisId } = get();
    const run = await startAnalysisRun(analysisId!, {
      seedNames: state.selectedSubjectNames,
      seedIds: state.selectedSubjectIds,
      force,
    });
    set({
      runId: run.runId,
      runStatus: 'running',
      runStartedAt: Date.now(),
      runFinishedAt: null,
      blacklistInfo: null,
      savedAt: Date.now(),
    });
  },
  /** 消费一条 SSE 事件 → 驱动步骤状态（幂等：重复事件可安全重放） */
  applyRunEvent: (event) => {
    const ev = event as {
      event?: string;
      stage?: string;
      status?: string;
      fromCache?: boolean;
      degraded?: boolean;
      summary?: string;
      candidateCount?: number;
      inserted?: number;
      updated?: number;
      skipped?: number;
      error?: string;
      durationMs?: number;
    };
    const { patchStep } = get();
    const name = ev.event ?? '';
    const status: StepStatus = ev.status === 'failed' ? 'failed' : 'running';

    const stageKey = (key: StepKey, summary?: string, extra?: Partial<StepInfo>) => {
      patchStep(key, { status, summary: summary ?? get().steps[key].summary, ...extra });
    };
    const finishStage = (key: StepKey, summary?: string, extra?: Partial<StepInfo>) => {
      const current = get().steps[key];
      const patch: Partial<StepInfo> = {
        status: 'completed',
        summary: summary ?? current.summary,
        fromCache: ev.fromCache === true,
        degraded: ev.degraded === true,
        ...extra,
      };
      // 后端事件携带的服务端权威耗时：与本地开始时间对齐，断线恢复场景更准确
      if (typeof ev.durationMs === 'number') {
        patch.durationMs = ev.durationMs;
        if (current.startedAt) patch.finishedAt = current.startedAt + ev.durationMs;
      }
      patchStep(key, patch);
    };

    switch (name) {
      case 'subgraph.started':
        stageKey('subgraph', '正在构建证据子图…');
        set({ currentStep: 'subgraph' });
        break;
      case 'subgraph.cache_hit':
      case 'subgraph.completed':
        finishStage('subgraph', ev.summary ?? '证据子图已生成');
        break;
      case 'community.started':
        stageKey('community', '正在发现风险群体…');
        set({ currentStep: 'community' });
        break;
      case 'community.cache_hit':
      case 'community.completed':
        finishStage('community', ev.summary ?? '风险群体已发现');
        break;
      case 'transmission.started':
        stageKey('transmission', '正在计算风险传导…');
        set({ currentStep: 'transmission' });
        break;
      case 'transmission.cache_hit':
      case 'transmission.completed':
        finishStage('transmission', ev.summary ?? '风险传导已计算');
        break;
      case 'blacklist.started':
        stageKey('report', '正在同步监管名单…');
        break;
      case 'blacklist.completed':
        set({
          blacklistInfo: {
            candidateCount: ev.candidateCount,
            inserted: ev.inserted,
            updated: ev.updated,
            skipped: ev.skipped,
          },
        });
        break;
      case 'report.started':
        stageKey('report', '正在生成治理报告…');
        set({ currentStep: 'report' });
        break;
      case 'report.completed':
        finishStage('report', ev.summary ?? '治理报告已生成');
        break;
      case 'analysis.completed':
        // 终态：runStatus 完成 + GET analysis 恢复权威步骤状态（含缓存/降级标记）
        set({ runStatus: 'completed' });
        void get().settleAutoRun('completed');
        break;
      case 'analysis.failed':
        // 保留已完成步骤，把当前 running 步置 failed（保留计时）
        set((state) => {
          const steps = { ...state.steps };
          for (const k of STEP_ORDER) {
            if (steps[k].status === 'running') {
              steps[k] = mergeStepInfo(steps[k], {
                status: 'failed',
                error: ev.error ?? '分析执行失败',
              });
            }
          }
          return { steps, runStatus: 'failed' as RunStatus };
        });
        void get().settleAutoRun('failed');
        break;
      default:
        break;
    }
  },
  /** 一键分析结束：SSE 收到 analysis.completed/failed 后调用（GET analysis 恢复权威终态） */
  settleAutoRun: async (status) => {
    set({ runStatus: status, runFinishedAt: Date.now() });
    const { analysisId } = get();
    if (analysisId) {
      // 结束后查询一次权威状态（SSE 可能漏掉 summary 细节）
      const run = await fetchAnalysis(analysisId);
      if (run?.steps) {
        set((state) => {
          const steps = { ...state.steps };
          for (const k of STEP_ORDER) {
            const s = run.steps[k];
            const patch = s ? serverStepPatch(s) : null;
            if (patch) {
              steps[k] = mergeStepInfo(steps[k], patch);
            }
          }
          return { steps, savedAt: Date.now() };
        });
      }
      // 面板回填：一键分析产物（子图/群体/传导/报告）写入 agentStore，
      // 并据此校正步骤状态（SSE 断流时后端中间步骤不落库，产物是权威依据）
      if (status === 'completed') {
        const results = await fetchAnalysisResults(analysisId);
        restorePanelsFromResults(results);
        if (results) {
          // 合并产物推导的步骤状态（保留计时字段）；补记完成时间钳制到运行结束时间
          set((state) => {
            const built = buildStepsFromResults(results) as Record<
              string,
              Partial<StepInfo>
            >;
            const steps = { ...state.steps };
            const runEnd = state.runFinishedAt ?? Date.now();
            for (const k of STEP_ORDER) {
              if (built[k]) {
                steps[k] = mergeStepInfo(steps[k], { ...built[k], finishedAt: runEnd });
              }
            }
            return { steps, savedAt: Date.now() };
          });
        }
      }
    }
    set({ savedAt: Date.now() });
  },
    }),
    {
      name: 'windeye.governanceStepStore.v2',
      version: 2,
      storage: createJSONStorage(() => localStorage),
      // 只持久化轻量状态（不含大对象 eventKnowledge 等）：
      // analysisId 是事实源索引，具体结果向后端/缓存恢复
      partialize: (state) => ({
        currentStep: state.currentStep,
        steps: pickLightSteps(state.steps),
        // 识别结果（主体/事件）持久化：刷新后仍留在页面上（识别卡片与勾选框直接消费）
        identifiedSubjects: state.identifiedSubjects,
        identifiedEvents: state.identifiedEvents,
        selectedSubjectNames: state.selectedSubjectNames,
        selectedSubjectIds: state.selectedSubjectIds,
        analysisId: state.analysisId,
        runId: state.runId,
        runStatus: state.runStatus,
        runStartedAt: state.runStartedAt,
        runFinishedAt: state.runFinishedAt,
        taskId: state.taskId,
        taskNo: state.taskNo,
        source: state.source,
        identifySummary: state.identifySummary,
        kgImportSummary: state.kgImportSummary,
        savedAt: Date.now(),
      }),
      onRehydrateStorage: () => (state) => {
        if (!state) return;
        const savedAt = state.savedAt || 0;
        if (savedAt > 0 && Date.now() - savedAt > SESSION_MAX_AGE_MS) {
          // 超过 24h：历史分析状态失效，需要重新分析
          state.restoredInvalid = true;
          state.restoredMessage = '历史分析状态已失效，需要重新分析';
          state.analysisId = null;
        } else {
          state.restoredInvalid = false;
          state.restoredMessage = '';
        }
        // 若 analysisId 仍有效，异步向后端恢复真实步骤状态
        if (state.analysisId) {
          setTimeout(() => {
            useGovernanceStepStore.getState().restoreFromServer();
          }, 0);
        }
      },
    },
  ),
);
