/**
 * 多领域数据采集 — 全局状态（zustand，按数据域 keyed）
 *
 * runs[domain]：各域的采集任务运行态（taskId/进度/日志/文件/摘要）
 * fileLists[domain]：各域源文件列表
 * domainsMeta：GET /domains 元数据（含投研来源选项）
 *
 * 动作语义对齐 RiskEventCrawl/store/riskEventCrawlStore（keyed 版）。
 */

import { create } from 'zustand';

import { defaultConfigFor } from './constants';
import * as api from './service';
import type {
  CrawlFile,
  CrawlLogEntry,
  DatasetCrawlConfig,
  DatasetDomainKey,
  DomainInfo,
  FileListResult,
  InvestSourceOption,
  RiskEventSourceOption,
  SourceProgress,
  SourceResult,
  TaskSummary,
} from './types';

const MAX_LOGS = 200;

export interface DomainRunState {
  taskId: string | null;
  isRunning: boolean;
  error: string | null;
  config: DatasetCrawlConfig;
  /** 子阶段进度（key = 阶段名：关键词 / 投研来源名） */
  stageProgress: Record<string, SourceProgress>;
  /** 本次任务已获取的文件 */
  files: CrawlFile[];
  logs: CrawlLogEntry[];
  summary: TaskSummary | null;
}

interface FileListState {
  loading: boolean;
  data: FileListResult | null;
  error: string | null;
}

interface DomainsMetaState {
  loading: boolean;
  data: DomainInfo[];
  investSources: InvestSourceOption[];
  riskEventSources: RiskEventSourceOption[];
  root: string;
  error: string | null;
}

interface DatasetCollectionState {
  runs: Partial<Record<DatasetDomainKey, DomainRunState>>;
  fileLists: Partial<Record<DatasetDomainKey, FileListState>>;
  domainsMeta: DomainsMetaState;

  // ── 元数据 ──
  loadDomains: () => Promise<void>;

  // ── 运行态动作（按域） ──
  setConfig: (domain: DatasetDomainKey, partial: Partial<DatasetCrawlConfig>) => void;
  getRun: (domain: DatasetDomainKey) => DomainRunState;
  startTask: (
    domain: DatasetDomainKey,
    taskId: string,
    config: DatasetCrawlConfig,
    stages: Array<[string, string]>,
  ) => void;
  updateStageProgress: (domain: DatasetDomainKey, progress: SourceProgress) => void;
  addFile: (domain: DatasetDomainKey, file: CrawlFile) => void;
  addLog: (domain: DatasetDomainKey, level: CrawlLogEntry['level'], message: string, source?: string) => void;
  setStageResult: (domain: DatasetDomainKey, result: SourceResult) => void;
  completeTask: (domain: DatasetDomainKey, summary: TaskSummary) => void;
  failTask: (domain: DatasetDomainKey, error: string) => void;
  cancelTask: (domain: DatasetDomainKey) => void;

  // ── 文件列表动作 ──
  refreshFileList: (domain: DatasetDomainKey) => Promise<void>;
}

function now(): string {
  return new Date().toLocaleTimeString();
}

function initialRun(domain: DatasetDomainKey): DomainRunState {
  return {
    taskId: null,
    isRunning: false,
    error: null,
    config: defaultConfigFor(domain),
    stageProgress: {},
    files: [],
    logs: [],
    summary: null,
  };
}

function withLog(state: DomainRunState, level: CrawlLogEntry['level'], message: string, source?: string): DomainRunState {
  const logs = [{ time: now(), level, message, source }, ...state.logs].slice(0, MAX_LOGS);
  return { ...state, logs };
}

export const useDatasetCollectionStore = create<DatasetCollectionState>((set, get) => ({
  runs: {},
  fileLists: {},
  domainsMeta: { loading: false, data: [], investSources: [], riskEventSources: [], root: '', error: null },

  loadDomains: async () => {
    set((state) => ({ domainsMeta: { ...state.domainsMeta, loading: true, error: null } }));
    try {
      const { domains, investSources, riskEventSources, root } = await api.fetchDomains();
      set({ domainsMeta: { loading: false, data: domains, investSources, riskEventSources, root, error: null } });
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

  setConfig: (domain, partial) =>
    set((state) => {
      const run = state.runs[domain] ?? initialRun(domain);
      return { runs: { ...state.runs, [domain]: { ...run, config: { ...run.config, ...partial } } } };
    }),

  getRun: (domain) => get().runs[domain] ?? initialRun(domain),

  startTask: (domain, taskId, config, stages) =>
    set((state) => {
      const stageProgress: Record<string, SourceProgress> = {};
      for (const [key, label] of stages) {
        stageProgress[key] = {
          source: key,
          sourceLabel: label,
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
      const run: DomainRunState = {
        taskId,
        isRunning: true,
        error: null,
        config,
        stageProgress,
        files: [],
        logs: [{ time: now(), level: 'info', message: `任务已启动: ${taskId}` }],
        summary: null,
      };
      return { runs: { ...state.runs, [domain]: run } };
    }),

  updateStageProgress: (domain, progress) =>
    set((state) => {
      const run = state.runs[domain] ?? initialRun(domain);
      const next: DomainRunState = {
        ...run,
        stageProgress: {
          ...run.stageProgress,
          [progress.source]: { ...run.stageProgress[progress.source], ...progress },
        },
      };
      return {
        runs: {
          ...state.runs,
          [domain]: progress.message ? withLog(next, 'info', `[${progress.sourceLabel}] ${progress.message}`, progress.source) : next,
        },
      };
    }),

  addFile: (domain, file) =>
    set((state) => {
      const run = state.runs[domain] ?? initialRun(domain);
      if (run.files.some((f) => f.filePath === file.filePath)) return state;
      return { runs: { ...state.runs, [domain]: { ...run, files: [...run.files, file] } } };
    }),

  addLog: (domain, level, message, source) =>
    set((state) => {
      const run = state.runs[domain] ?? initialRun(domain);
      return { runs: { ...state.runs, [domain]: withLog(run, level, message, source) } };
    }),

  setStageResult: (domain, result) =>
    set((state) => {
      const run = state.runs[domain] ?? initialRun(domain);
      const existing = run.stageProgress[result.source];
      const next: DomainRunState = {
        ...run,
        stageProgress: {
          ...run.stageProgress,
          [result.source]: {
            ...existing,
            source: result.source,
            sourceLabel: result.sourceLabel || existing?.sourceLabel || result.source,
            status: (result.status === 'completed' ? 'completed' : result.status) as SourceProgress['status'],
            downloaded: result.downloaded ?? existing?.downloaded ?? 0,
            skipped: result.skipped ?? existing?.skipped ?? 0,
            matched: result.matched ?? existing?.matched ?? 0,
            message: result.error || `完成: ${result.fileCount ?? 0} 个文件`,
          },
        },
      };
      const failed = result.status !== 'completed';
      return {
        runs: {
          ...state.runs,
          [domain]: withLog(
            next,
            failed ? 'error' : 'success',
            `[${result.sourceLabel}] ${failed ? '失败' : '采集完成'}: ${result.fileCount ?? result.downloaded ?? 0} 文件${result.error ? ` (${result.error})` : ''}`,
            result.source,
          ),
        },
      };
    }),

  completeTask: (domain, summary) =>
    set((state) => {
      const run = state.runs[domain] ?? initialRun(domain);
      const next: DomainRunState = { ...run, isRunning: false, summary };
      return {
        runs: {
          ...state.runs,
          [domain]: withLog(
            next,
            summary.status === 'failed' ? 'error' : 'success',
            `任务完成: 新下载 ${summary.totalFilesDownloaded} 个文件，跳过已存在 ${summary.totalFilesSkipped} 个`,
          ),
        },
      };
    }),

  failTask: (domain, error) =>
    set((state) => {
      const run = state.runs[domain] ?? initialRun(domain);
      const next: DomainRunState = { ...run, isRunning: false, error };
      return { runs: { ...state.runs, [domain]: withLog(next, 'error', `任务失败: ${error}`) } };
    }),

  cancelTask: (domain) =>
    set((state) => {
      const run = state.runs[domain] ?? initialRun(domain);
      const next: DomainRunState = { ...run, isRunning: false };
      return { runs: { ...state.runs, [domain]: withLog(next, 'info', '任务已取消') } };
    }),

  refreshFileList: async (domain) => {
    set((state) => {
      const fl = state.fileLists[domain] ?? { loading: false, data: null, error: null };
      return { fileLists: { ...state.fileLists, [domain]: { ...fl, loading: true, error: null } } };
    });
    try {
      const data = await api.fetchDomainFiles(domain);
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
}));
