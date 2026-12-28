/**
 * 多领域数据采集 — 类型定义
 * 与后端 modules/dataset/collection（models.py / domains.py / file_store.py）契约对齐。
 */

export type DatasetDomainKey = 'news_sentiment' | 'risk_event' | 'research_advisory' | 'regulation';

/** GET /api/v1/dataset/domains 返回的域元数据 */
export interface DomainInfo {
  key: DatasetDomainKey;
  label: string;
  description: string;
  hasCrawler: boolean;
  crawlerKey: string;
  crawlerLabel: string;
  crawlerNote: string;
  stageLabel: string;
  allowedSuffixes: string[];
  defaultTimeoutSeconds: number;
  storagePath: string;
  fileCount: number;
  totalSize: number;
  totalSizeDisplay: string;
}

/** 投研数据来源选项 */
export interface InvestSourceOption {
  name: string;
  label: string;
  allowedDomains: string[];
  maxPages: number;
  maxDepth: number;
}

/** 风险事件交易所来源选项（sse/szse/bse/csrc） */
export interface RiskEventSourceOption {
  name: string;
  label: string;
}

/** 采集配置（前端形态） */
export interface DatasetCrawlConfig {
  keywords: string[];
  dateStart: string;
  dateEnd: string;
  companyKeywords: string[];
  companyMatchScope: 'title' | 'title_body';
  maxPages: number;
  maxDepth?: number;
  sources: string[];
  /** 风险事件域：Selenium 无头模式（仅 risk_event 用） */
  headless?: boolean;
}

/** SSE source_progress 载荷 */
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

/** SSE file_downloaded 载荷 */
export interface CrawlFile {
  source: string;
  sourceLabel: string;
  fileName: string;
  filePath: string;
  sizeBytes: number;
  collectedAt: string;
  isExisting: boolean;
}

/** SSE source_complete / task_complete.sourceResults 元素 */
export interface SourceResult {
  source: string;
  sourceLabel: string;
  status: string;
  mode: string;
  error: string | null;
  downloaded: number;
  filesDownloaded?: number;
  filesSkipped?: number;
  matched: number;
  matchedFiles?: number;
  skipped: number;
  fileCount?: number;
}

/** 任务完成摘要 */
export interface TaskSummary {
  status: string;
  totalFilesDownloaded: number;
  totalFilesSkipped: number;
  totalFiles: number;
  sourceResults: SourceResult[];
}

/** GET /{domain}/files 条目 */
export interface DatasetFileItem {
  name: string;
  relPath: string;
  suffix: string;
  sizeBytes: number;
  sizeDisplay: string;
  modifiedAt: string;
}

/** GET /{domain}/files 响应 */
export interface FileListResult {
  domain: string;
  files: DatasetFileItem[];
  stats: {
    fileCount: number;
    totalSize: number;
    totalSizeDisplay: string;
  };
}

/** POST /{domain}/uploads 响应 */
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

/** 运行日志条目 */
export interface CrawlLogEntry {
  time: string;
  level: 'info' | 'success' | 'error' | 'warning';
  message: string;
  source?: string;
}
