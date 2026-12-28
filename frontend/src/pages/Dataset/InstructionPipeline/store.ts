/**
 * 多领域微调指令集构建 — 全局状态（zustand）
 *
 * 五块状态：
 * - domainsMeta：GET /domains 域配置摘要 + 样本统计（含运行中任务探测）
 * - fileLists[domain]：各域语料文件列表（dataset_sources）
 * - selectedFiles：跨域已选语料（进入流水线的输入）
 * - config：流水线配置（路由域 / 覆盖参数 / 成本护栏）
 * - run：全局单任务运行态（文件进度 / 实时样本流 / 日志 / 汇总）
 * - library：样本库分页查询态
 *
 * SSE 事件由 applyEvent 统一归约（hook 只负责流解析）。
 */

import { create } from 'zustand';

import { ALL_STRATEGIES, DOMAIN_LABELS, MAX_LIVE_SAMPLES, MAX_LOGS, defaultConfig } from './constants';
import * as api from './service';
import type {
  DomainSummary,
  FileListResult,
  FileProgress,
  InstructionDomainKey,
  InstructionSample,
  LiveSample,
  PipelineConfig,
  PipelineLogEntry,
  SelectedFile,
  TaskStats,
  TaskStatus,
} from './types';

function now(): string {
  return new Date().toLocaleTimeString();
}

function withLog(
  logs: PipelineLogEntry[],
  level: PipelineLogEntry['level'],
  message: string,
): PipelineLogEntry[] {
  return [{ time: now(), level, message }, ...logs].slice(0, MAX_LOGS);
}

interface FileListState {
  loading: boolean;
  data: FileListResult | null;
  error: string | null;
}

interface RunState {
  taskId: string | null;
  isRunning: boolean;
  /** 前端记录的启动时刻（ms），用于计时展示 */
  startedAt: number;
  error: string | null;
  finalStatus: 'completed' | 'cancelled' | 'failed' | null;
  stats: TaskStats | null;
  files: FileProgress[];
  /** 实时样本流（最新在前，≤200） */
  samples: LiveSample[];
  logs: PipelineLogEntry[];
}

interface LibraryState {
  loading: boolean;
  domain: InstructionDomainKey | 'all';
  q: string;
  type: string;
  page: number;
  pageSize: number;
  total: number;
  items: InstructionSample[];
  error: string | null;
}

interface InstructionPipelineState {
  domainsMeta: {
    loading: boolean;
    data: DomainSummary[];
    strategyLabels: Record<string, string>;
    activeTask: TaskStatus | null;
    error: string | null;
  };
  fileLists: Partial<Record<InstructionDomainKey, FileListState>>;
  selectedFiles: SelectedFile[];
  config: PipelineConfig;
  run: RunState;
  library: LibraryState;

  // ── 元数据 / 语料 ──
  loadDomains: () => Promise<void>;
  refreshFileList: (domain: InstructionDomainKey) => Promise<void>;

  // ── 选择 ──
  toggleFile: (file: SelectedFile, selected: boolean) => void;
  clearSelection: () => void;

  // ── 配置 ──
  setConfig: (partial: Partial<PipelineConfig>) => void;

  // ── 运行态 ──
  startRun: (taskId: string, files: SelectedFile[]) => void;
  attachRun: (taskId: string, files: Array<{ domain: string; relPath: string }>) => void;
  applyEvent: (event: string, data: Record<string, any>) => void;
  cancelRun: () => void;
  failRun: (error: string) => void;
  resetRun: () => void;

  // ── 样本库 ──
  loadSamples: (overrides?: Partial<LibraryState>) => Promise<void>;
}

function initialRun(): RunState {
  return {
    taskId: null,
    isRunning: false,
    startedAt: 0,
    error: null,
    finalStatus: null,
    stats: null,
    files: [],
    samples: [],
    logs: [],
  };
}

function initialLibrary(): LibraryState {
  return {
    loading: false,
    domain: 'all',
    q: '',
    type: '',
    page: 1,
    pageSize: 10,
    total: 0,
    items: [],
    error: null,
  };
}

/** upsert 单文件进度（按 relPath 定位，file_start 事件携带） */
function patchFile(run: RunState, relPath: string, patch: Partial<FileProgress>): RunState {
  const idx = run.files.findIndex((f) => f.key === relPath);
  if (idx < 0) return run;
  const files = run.files.slice();
  files[idx] = { ...files[idx], ...patch };
  return { ...run, files };
}

/** upsert 单文件进度（按 fileName 定位 — file_chunked/classified 等事件仅携带 fileName） */
function patchFileByName(run: RunState, fileName: string, patch: Partial<FileProgress>): RunState {
  const idx = run.files.findIndex((f) => f.fileName === fileName);
  if (idx < 0) return run;
  const files = run.files.slice();
  files[idx] = { ...files[idx], ...patch };
  return { ...run, files };
}

export const useInstructionPipelineStore = create<InstructionPipelineState>((set, get) => ({
  domainsMeta: { loading: false, data: [], strategyLabels: {}, activeTask: null, error: null },
  fileLists: {},
  selectedFiles: [],
  config: defaultConfig(),
  run: initialRun(),
  library: initialLibrary(),

  loadDomains: async () => {
    set((state) => ({ domainsMeta: { ...state.domainsMeta, loading: true, error: null } }));
    try {
      const { domains, strategyLabels, activeTask } = await api.fetchDomains();
      set({ domainsMeta: { loading: false, data: domains, strategyLabels, activeTask, error: null } });
    } catch (err) {
      set((state) => ({
        domainsMeta: {
          ...state.domainsMeta,
          loading: false,
          error: err instanceof Error ? err.message : String(err),
        },
      }));
    }
  },

  refreshFileList: async (domain) => {
    set((state) => {
      const fl = state.fileLists[domain] ?? { loading: false, data: null, error: null };
      return { fileLists: { ...state.fileLists, [domain]: { ...fl, loading: true, error: null } } };
    });
    try {
      const data = await api.fetchSourceFiles(domain);
      set((state) => ({
        fileLists: { ...state.fileLists, [domain]: { loading: false, data, error: null } },
      }));
    } catch (err) {
      set((state) => {
        const fl = state.fileLists[domain] ?? { loading: false, data: null, error: null };
        return {
          fileLists: {
            ...state.fileLists,
            [domain]: { ...fl, loading: false, error: err instanceof Error ? err.message : String(err) },
          },
        };
      });
    }
  },

  toggleFile: (file, selected) =>
    set((state) => {
      if (selected) {
        if (state.selectedFiles.some((f) => f.domain === file.domain && f.relPath === file.relPath)) {
          return state;
        }
        return { selectedFiles: [...state.selectedFiles, file] };
      }
      return {
        selectedFiles: state.selectedFiles.filter(
          (f) => !(f.domain === file.domain && f.relPath === file.relPath),
        ),
      };
    }),

  clearSelection: () => set({ selectedFiles: [] }),

  setConfig: (partial) => set((state) => ({ config: { ...state.config, ...partial } })),

  startRun: (taskId, files) =>
    set({
      selectedFiles: files,
      run: {
        taskId,
        isRunning: true,
        startedAt: Date.now(),
        error: null,
        finalStatus: null,
        stats: null,
        files: files.map((f) => ({
          key: f.relPath,
          fileName: f.name,
          domainFolder: f.domain,
          status: 'pending',
          chunksDone: 0,
          generated: 0,
          augmented: 0,
          rejected: 0,
        })),
        samples: [],
        logs: [{ time: now(), level: 'info', message: `任务已启动: ${taskId}（${files.length} 个文件）` }],
      },
    }),

  /** 页面加载时重连运行中任务（文件进度只含后续事件覆盖的部分） */
  attachRun: (taskId, files) =>
    set(() => ({
      run: {
        ...initialRun(),
        taskId,
        isRunning: true,
        startedAt: Date.now(),
        files: files.map((f) => ({
          key: f.relPath,
          fileName: f.relPath.split('/').pop() || f.relPath,
          domainFolder: f.domain,
          status: 'pending',
          chunksDone: 0,
          generated: 0,
          augmented: 0,
          rejected: 0,
        })),
        logs: [
          { time: now(), level: 'info', message: `检测到运行中任务 ${taskId}，已重新连接事件流（已过阶段不回放）` },
        ],
      },
      // 重连时保持 config 不变；_active_streams 里任务的 overrides 不再可知
    })),

  applyEvent: (event, data) =>
    set((state) => {
      const run = state.run;
      if (!run.taskId) return state;
      let next: RunState = run;

      switch (event) {
        case 'task_start': {
          const files = (data.files as Array<{ domain: string; relPath: string }> | undefined) ?? [];
          if (files.length > 0 && run.files.length === 0) {
            next = {
              ...next,
              files: files.map((f) => ({
                key: f.relPath,
                fileName: f.relPath.split('/').pop() || f.relPath,
                domainFolder: f.domain,
                status: 'pending',
                chunksDone: 0,
                generated: 0,
                augmented: 0,
                rejected: 0,
              })),
            };
          }
          next = { ...next, logs: withLog(next.logs, 'info', `任务开始（${data.fileCount ?? files.length} 个文件）`) };
          break;
        }

        case 'file_start': {
          next = patchFile(next, data.relPath, { status: 'running' });
          next = { ...next, logs: withLog(next.logs, 'info', `开始处理: ${data.fileName}`) };
          break;
        }

        case 'file_chunked': {
          next = patchFileByName(next, data.fileName, { chunkCount: data.chunkCount, chunkStrategy: data.strategy });
          next = {
            ...next,
            logs: withLog(
              next.logs,
              'info',
              `${data.fileName}: ${data.charCount} 字符 → ${data.chunkCount} 分块（${data.strategy}）`,
            ),
          };
          break;
        }

        case 'file_classified': {
          next = patchFileByName(next, data.fileName, {
            routedDomain: data.domain,
            routedBy: data.routedBy,
          });
          const label = DOMAIN_LABELS[data.domain as InstructionDomainKey] ?? data.domain;
          next = {
            ...next,
            logs: withLog(
              next.logs,
              'info',
              `${data.fileName}: ${data.routedBy === 'pinned' ? '固定路由' : '智能路由'} → ${label}`,
            ),
          };
          break;
        }

        case 'file_note': {
          next = { ...next, logs: withLog(next.logs, 'warning', `${data.fileName}: ${data.message}`) };
          break;
        }

        case 'file_error': {
          const idx = next.files.findIndex((f) => f.fileName === data.fileName);
          if (idx >= 0) {
            const files = next.files.slice();
            files[idx] = { ...files[idx], status: 'error', error: data.error };
            next = { ...next, files };
          }
          next = { ...next, logs: withLog(next.logs, 'error', `${data.fileName}: ${data.error}`) };
          break;
        }

        case 'file_skipped': {
          const idx = next.files.findIndex((f) => f.fileName === data.fileName);
          if (idx >= 0) {
            const files = next.files.slice();
            files[idx] = { ...files[idx], status: 'skipped', note: data.reason };
            next = { ...next, files };
          }
          next = { ...next, logs: withLog(next.logs, 'info', `${data.fileName}: ${data.reason}`) };
          break;
        }

        case 'chunk_start': {
          const idx = next.files.findIndex((f) => f.fileName === data.fileName);
          if (idx >= 0) {
            const files = next.files.slice();
            files[idx] = {
              ...files[idx],
              currentChunk: data.chunkIndex,
              chunkCount: files[idx].chunkCount ?? data.totalChunks,
              currentRound: data.round,
              totalRounds: data.rounds,
            };
            next = { ...next, files };
          }
          next = {
            ...next,
            logs: withLog(
              next.logs,
              'info',
              `${data.fileName}: 分块 ${data.chunkIndex}/${data.totalChunks} · 轮次 ${data.round}/${data.rounds} · 深度[${String(data.depth ?? '').slice(0, 30)}…]`,
            ),
          };
          break;
        }

        case 'chunk_note': {
          next = {
            ...next,
            logs: withLog(next.logs, 'warning', `${data.fileName} 分块 ${data.chunkIndex}: ${data.message}`),
          };
          break;
        }

        case 'sample_saved': {
          const sample: LiveSample = {
            sampleId: data.sampleId,
            domain: data.domain,
            fileName: data.fileName,
            chunkIndex: data.chunkIndex,
            type: data.type,
            instruction: data.instruction,
            criticScore: data.criticScore,
            time: now(),
          };
          next = { ...next, samples: [sample, ...next.samples].slice(0, MAX_LIVE_SAMPLES) };
          break;
        }

        case 'sample_rejected': {
          next = {
            ...next,
            logs: withLog(
              next.logs,
              'info',
              `淘汰 ${data.type}（${data.overallQuality ?? '—'} 分）: ${String(data.reason ?? '').slice(0, 60)}`,
            ),
          };
          break;
        }

        case 'chunk_complete': {
          const idx = next.files.findIndex((f) => f.fileName === data.fileName);
          if (idx >= 0) {
            const files = next.files.slice();
            files[idx] = {
              ...files[idx],
              chunksDone: files[idx].chunksDone + 1,
              generated: files[idx].generated + (data.generated ?? 0),
              augmented: files[idx].augmented + (data.augmented ?? 0),
              rejected: files[idx].rejected + (data.rejected ?? 0),
            };
            next = { ...next, files };
          }
          next = {
            ...next,
            logs: withLog(
              next.logs,
              'success',
              `${data.fileName} 分块 ${data.chunkIndex} 完成: 生成 ${data.generated} · 增强 ${data.augmented} · 淘汰 ${data.rejected}`,
            ),
          };
          break;
        }

        case 'file_complete': {
          const idx = next.files.findIndex((f) => f.fileName === data.fileName);
          if (idx >= 0) {
            const files = next.files.slice();
            files[idx] = {
              ...files[idx],
              status: 'completed',
              generated: data.generated ?? files[idx].generated,
              augmented: data.augmented ?? files[idx].augmented,
              rejected: data.rejected ?? files[idx].rejected,
            };
            next = { ...next, files };
          }
          next = {
            ...next,
            logs: withLog(
              next.logs,
              'success',
              `${data.fileName} 完成: 生成 ${data.generated} · 增强 ${data.augmented} · 淘汰 ${data.rejected}（累计 API ${data.elapsedApiCalls} 次）`,
            ),
          };
          break;
        }

        case 'task_complete': {
          const stats = data.stats as TaskStats;
          next = {
            ...next,
            isRunning: false,
            finalStatus: 'completed',
            stats,
            logs: withLog(
              next.logs,
              'success',
              `任务完成: ${stats?.files ?? 0} 文件 · 生成 ${stats?.generated ?? 0} · 增强 ${stats?.augmented ?? 0} · ` +
                `淘汰 ${stats?.rejected ?? 0} · API ${stats?.apiCalls ?? 0} 次 · ${stats?.elapsedSeconds ?? 0}s`,
            ),
          };
          break;
        }

        case 'task_cancelled': {
          next = {
            ...next,
            isRunning: false,
            finalStatus: 'cancelled',
            stats: (data.stats as TaskStats) ?? next.stats,
            logs: withLog(next.logs, 'info', '任务已取消（已产生的样本已入库）'),
          };
          break;
        }

        case 'task_error': {
          next = {
            ...next,
            isRunning: false,
            finalStatus: 'failed',
            error: data.error ?? '未知错误',
            stats: (data.stats as TaskStats) ?? next.stats,
            logs: withLog(next.logs, 'error', `任务异常: ${data.error}`),
          };
          break;
        }

        default:
          break;
      }

      return { run: next };
    }),

  cancelRun: () =>
    set((state) => ({
      run: state.run.isRunning
        ? { ...state.run, logs: withLog(state.run.logs, 'info', '已请求取消，等待任务停止…') }
        : state.run,
    })),

  failRun: (error) =>
    set((state) => {
      if (!state.run.isRunning) return state;
      return {
        run: { ...state.run, isRunning: false, error, finalStatus: 'failed', logs: withLog(state.run.logs, 'error', `事件流中断: ${error}`) },
      };
    }),

  resetRun: () => set({ run: initialRun() }),

  loadSamples: async (overrides) => {
    const current = get().library;
    const merged: LibraryState = { ...current, ...overrides };
    // 过滤条件变化时回到第一页（显式传 page 除外）
    if (
      overrides &&
      (overrides.domain !== undefined || overrides.q !== undefined || overrides.type !== undefined) &&
      overrides.page === undefined
    ) {
      merged.page = 1;
    }
    set({ library: { ...merged, loading: true } });
    try {
      const result = await api.fetchSamples({
        domain: merged.domain === 'all' ? undefined : merged.domain,
        q: merged.q,
        type: merged.type || undefined,
        page: merged.page,
        pageSize: merged.pageSize,
      });
      set((state) => ({
        library: { ...state.library, loading: false, total: result.total, items: result.items, error: null },
      }));
    } catch (err) {
      set((state) => ({
        library: {
          ...state.library,
          loading: false,
          error: err instanceof Error ? err.message : String(err),
        },
      }));
    }
  },
}));

/** 当前配置对应的域默认参数（auto 模式取 news_sentiment 作参考展示） */
export function referenceDomainSummary(
  domains: DomainSummary[],
  domain: string,
): DomainSummary | undefined {
  const key = domain === 'auto' ? 'news_sentiment' : domain;
  return domains.find((d) => d.key === key);
}

/** 全量策略（覆盖模式下未勾选任何策略时按全部下发） */
export function effectiveStrategies(config: PipelineConfig): string[] {
  return config.strategies.length > 0 ? config.strategies : [...ALL_STRATEGIES];
}
