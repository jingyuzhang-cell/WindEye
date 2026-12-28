/**
 * 多领域微调指令集构建 — 类型定义
 * 与后端 api/instruction_routes.py + modules/dataset/instruction 契约对齐。
 */

export type InstructionDomainKey =
  | 'news_sentiment'
  | 'risk_event'
  | 'research_advisory'
  | 'regulation';

/** 任务路由域：'auto' 智能路由或固定四域 */
export type RunDomain = InstructionDomainKey | 'auto';

/** GET /api/v1/instruction/domains 单域摘要 */
export interface DomainSummary {
  key: InstructionDomainKey;
  label: string;
  /** 域配置文件中的业务名（如"资本市场风险事件识别"） */
  domainName: string;
  roundsPerChunk: number;
  generationsPerChunk: number;
  depthCount: number;
  criticThreshold: number;
  parallelAugmentation: boolean;
  strategies: string[];
  maxConcurrentRequests: number;
  maxConcurrentChunks: number;
  rolePreview: string;
  strategyLabels: Record<string, string>;
  sampleStats: { total: number; original: number; augmented: number };
  fileCount: number;
}

/** GET /domains 响应 */
export interface DomainsResult {
  success: boolean;
  domains: DomainSummary[];
  strategyLabels: Record<string, string>;
  activeTask: TaskStatus | null;
}

/** 任务计数（task_complete.stats / GET /tasks/{id}.stats） */
export interface TaskStats {
  files: number;
  filesSkipped: number;
  chunksProcessed: number;
  generated: number;
  augmented: number;
  rejected: number;
  duplicates: number;
  apiCalls: number;
  elapsedSeconds: number;
}

/** GET /tasks/{id} 任务状态 */
export interface TaskStatus {
  taskId: string;
  domain: RunDomain;
  status: 'pending' | 'running' | 'completed' | 'failed' | 'cancelled';
  files: Array<{ domain: InstructionDomainKey; relPath: string }>;
  overrides: Record<string, unknown>;
  startedAt: string;
  completedAt: string;
  stats: Partial<TaskStats> | null;
}

/** 已选语料条目 */
export interface SelectedFile {
  domain: InstructionDomainKey;
  relPath: string;
  name: string;
  sizeDisplay?: string;
}

/** GET /sources/{domain}/files 条目（与采集页 DatasetFileItem 同构） */
export interface SourceFileItem {
  name: string;
  relPath: string;
  suffix: string;
  sizeBytes: number;
  sizeDisplay: string;
  modifiedAt: string;
}

export interface FileListResult {
  domain: string;
  files: SourceFileItem[];
  stats: { fileCount: number; totalSize: number; totalSizeDisplay: string };
}

/** POST /sources/{domain}/upload 响应 */
export interface UploadResult {
  success: boolean;
  domain: string;
  saved: Array<{
    name: string;
    savedName: string;
    relPath: string;
    sizeBytes: number;
    sizeDisplay: string;
    sha256: string;
  }>;
  rejected: Array<{ name: string; reason: string }>;
  count: number;
}

/** POST /preview/chunk 单文件结果 */
export interface ChunkPreview {
  fileName: string;
  domainFolder?: string;
  relPath: string;
  charCount?: number;
  pageCount?: number;
  chunkCount?: number;
  decision?: {
    strategy: string;
    reason: string;
    confidence: number;
    params: Record<string, unknown>;
    documentType: string;
  };
  sampleChunks?: Array<{
    index: number;
    chars: number;
    semanticScore: number;
    heading: string;
    preview: string;
  }>;
  error?: string;
}

/** 流水线配置（前端形态） */
export interface PipelineConfig {
  domain: RunDomain;
  /** 开启后 rounds/perChunk/strategies/threshold 作为覆盖参数下发；关闭 = 各文件跟随域配置 */
  overrideParams: boolean;
  roundsPerChunk: number;
  generationsPerChunk: number;
  strategies: string[];
  criticThreshold: number;
  skipCritic: boolean;
  maxChunks: number;
}

/** 下发的覆盖参数（仅含开启覆盖的字段） */
export interface TaskOverridesPayload {
  roundsPerChunk?: number;
  generationsPerChunk?: number;
  strategies?: string[];
  criticThreshold?: number;
  skipCritic?: boolean;
  maxChunks?: number;
}

/** 样本条目（GET /samples items / GET /samples/{id}.sample） */
export interface InstructionSample {
  id: number;
  domain: InstructionDomainKey;
  instruction: string;
  input: string;
  output: string;
  metadata: Record<string, unknown>;
  /** metadata.type：original | augmented_{strategy} | ''（导入样本可能为空） */
  type: string;
  source: string;
  criticScore: number | null;
  /** unix 秒 */
  createdAt: number;
}

export interface SampleListResult {
  success: boolean;
  total: number;
  page: number;
  pageSize: number;
  items: InstructionSample[];
}

// ── SSE 事件载荷（camelCase，见 pipeline_service._emit） ────────────────

/** sample_saved 载荷（实时样本流条目） */
export interface LiveSample {
  sampleId: number;
  domain: string;
  fileName: string;
  chunkIndex: number;
  type: string;
  instruction: string;
  criticScore?: number;
  time: string;
}

/** 单文件进度（store 聚合态） */
export interface FileProgress {
  key: string; // relPath
  fileName: string;
  domainFolder: string;
  status: 'pending' | 'running' | 'completed' | 'skipped' | 'error';
  routedDomain?: string;
  routedBy?: string;
  chunkStrategy?: string;
  chunkCount?: number;
  chunksDone: number;
  currentChunk?: number;
  currentRound?: number;
  totalRounds?: number;
  generated: number;
  augmented: number;
  rejected: number;
  note?: string;
  error?: string;
}

/** 运行日志条目 */
export interface PipelineLogEntry {
  time: string;
  level: 'info' | 'success' | 'error' | 'warning';
  message: string;
}
