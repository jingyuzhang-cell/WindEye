import { create } from 'zustand';

// ── Types ────────────────────────────────────────────────────────────

export interface CrawlConfig {
  sources: string[];
  dateStart: string;
  dateEnd: string;
  keywords: string[];
  maxPages: number;
  maxFiles: number;
}

export interface SourceProgress {
  source: string;
  sourceLabel: string;
  status: 'pending' | 'running' | 'completed' | 'failed' | 'cancelled';
  page: number;
  totalPages: number;
  scanned: number;
  matched: number;
  downloaded: number;
  skipped: number;
  failed: number;
  message: string;
}

export interface CrawlFile {
  source: string;
  sourceLabel: string;
  fileName: string;
  filePath: string;
  sizeBytes: number;
  collectedAt: string;
  isExisting: boolean;
}

export interface SourceResult {
  source: string;
  sourceLabel: string;
  status: string;
  mode: string;
  error: string | null;
  downloaded: number;
  matched: number;
  skipped: number;
  fileCount: number;
}

export interface TaskSummary {
  taskId: string;
  sources: string[];
  status: string;
  startedAt: string;
  completedAt: string;
  results: Record<string, SourceResult>;
}

interface RiskEventCrawlState {
  // ── Task ──
  taskId: string | null;
  isRunning: boolean;
  error: string | null;

  // ── Config ──
  config: CrawlConfig;

  // ── Per-source progress ──
  sourceProgress: Record<string, SourceProgress>;

  // ── Files ──
  files: CrawlFile[];

  // ── Logs ──
  logs: Array<{ time: string; level: string; message: string; source?: string }>;

  // ── Summary (after completion) ──
  summary: { totalFilesDownloaded: number; totalFilesSkipped: number; sourceResults: SourceResult[] } | null;

  // ── Actions ──
  setConfig: (config: Partial<CrawlConfig>) => void;
  startTask: (taskId: string, config: CrawlConfig) => void;
  updateSourceProgress: (progress: SourceProgress) => void;
  addFile: (file: CrawlFile) => void;
  addLog: (level: string, message: string, source?: string) => void;
  setSourceResult: (result: SourceResult) => void;
  completeTask: (summary: { totalFilesDownloaded: number; totalFilesSkipped: number; sourceResults: SourceResult[] }) => void;
  failTask: (error: string) => void;
  cancelTask: () => void;
  reset: () => void;
}

// ── Initial state ────────────────────────────────────────────────────

const initialConfig: CrawlConfig = {
  sources: ['sse', 'szse', 'bse'],
  dateStart: '',
  dateEnd: '',
  keywords: [],
  maxPages: 5,
  maxFiles: 0,
};

const SOURCE_LABELS: Record<string, string> = {
  sse: '上交所',
  szse: '深交所',
  bse: '北交所',
};

function makeInitialProgress(source: string): SourceProgress {
  return {
    source,
    sourceLabel: SOURCE_LABELS[source] || source.toUpperCase(),
    status: 'pending',
    page: 0,
    totalPages: 0,
    scanned: 0,
    matched: 0,
    downloaded: 0,
    skipped: 0,
    failed: 0,
    message: '',
  };
}

// ── Store ────────────────────────────────────────────────────────────

export const useRiskEventCrawlStore = create<RiskEventCrawlState>((set) => ({
  taskId: null,
  isRunning: false,
  error: null,
  config: { ...initialConfig },
  sourceProgress: {},
  files: [],
  logs: [],
  summary: null,

  setConfig: (partial) =>
    set((state) => ({
      config: { ...state.config, ...partial },
    })),

  startTask: (taskId, config) =>
    set((state) => {
      const sourceProgress: Record<string, SourceProgress> = {};
      for (const source of config.sources) {
        sourceProgress[source] = makeInitialProgress(source);
      }
      return {
        taskId,
        isRunning: true,
        error: null,
        config: { ...state.config, ...config },
        sourceProgress,
        files: [],
        logs: [
          {
            time: new Date().toLocaleTimeString(),
            level: 'info',
            message: `任务已启动: ${taskId}`,
          },
        ],
        summary: null,
      };
    }),

  updateSourceProgress: (progress) =>
    set((state) => ({
      sourceProgress: {
        ...state.sourceProgress,
        [progress.source]: { ...state.sourceProgress[progress.source], ...progress },
      },
      logs: progress.message
        ? [
            {
              time: new Date().toLocaleTimeString(),
              level: 'info',
              message: `[${progress.sourceLabel}] ${progress.message}`,
              source: progress.source,
            },
            ...state.logs,
          ].slice(0, 200)
        : state.logs,
    })),

  addFile: (file) =>
    set((state) => ({
      files: state.files.some((f) => f.filePath === file.filePath)
        ? state.files
        : [...state.files, file],
    })),

  addLog: (level, message, source) =>
    set((state) => ({
      logs: [
        {
          time: new Date().toLocaleTimeString(),
          level,
          message: source ? `[${SOURCE_LABELS[source] || source}] ${message}` : message,
          source,
        },
        ...state.logs,
      ].slice(0, 200),
    })),

  setSourceResult: (result) =>
    set((state) => ({
      sourceProgress: {
        ...state.sourceProgress,
        [result.source]: {
          ...state.sourceProgress[result.source],
          status: result.status === 'completed' ? 'completed' : 'failed',
          downloaded: result.downloaded,
          matched: result.matched,
          skipped: result.skipped,
          message: result.error || `完成: ${result.fileCount} 个文件`,
        },
      },
      logs: [
        {
          time: new Date().toLocaleTimeString(),
          level: result.error ? 'error' : 'success',
          message: `[${result.sourceLabel}] ${result.status === 'completed' ? '采集完成' : '失败'}: ${result.fileCount} 文件${result.error ? ' (' + result.error + ')' : ''}`,
          source: result.source,
        },
        ...state.logs,
      ].slice(0, 200),
    })),

  completeTask: (summary) =>
    set((state) => ({
      isRunning: false,
      summary,
      logs: [
        {
          time: new Date().toLocaleTimeString(),
          level: 'success',
          message: `采集完成: 共 ${summary.totalFilesDownloaded} 个文件`,
        },
        ...state.logs,
      ].slice(0, 200),
    })),

  failTask: (error) =>
    set((state) => ({
      isRunning: false,
      error,
      logs: [
        {
          time: new Date().toLocaleTimeString(),
          level: 'error',
          message: `任务失败: ${error}`,
        },
        ...state.logs,
      ].slice(0, 200),
    })),

  cancelTask: () =>
    set((state) => ({
      isRunning: false,
      logs: [
        {
          time: new Date().toLocaleTimeString(),
          level: 'info',
          message: '任务已取消',
        },
        ...state.logs,
      ].slice(0, 200),
    })),

  reset: () =>
    set({
      taskId: null,
      isRunning: false,
      error: null,
      sourceProgress: {},
      files: [],
      logs: [],
      summary: null,
    }),
}));
