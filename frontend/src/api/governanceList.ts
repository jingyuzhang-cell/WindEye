import { request } from '@umijs/max';

export interface BlacklistItem {
  id: number;
  subject_id?: string | null;
  subject_name: string;
  subject_type?: string;
  risk_level: number;
  risk_score?: number | null;
  reason?: string | null;
  source?: string;
  source_file?: string | null;
  /** 企业内码（图谱/导入回填） */
  inner_code?: string | null;
  /** 证据摘要（图谱导入/自动分析写入） */
  evidence_summary?: string | null;
  status?: number;
  created_by?: string | null;
  created_at?: string | null;
}

export interface WhitelistItem {
  id: number;
  subject_id?: string | null;
  subject_name: string;
  subject_type?: string;
  weight?: number | null;
  sampled_times?: number;
  last_checked_at?: string | null;
  reason?: string | null;
  source?: string;
  status?: number;
  /** 企业内码（上市公司主键，导入回填） */
  inner_code?: string | null;
  /** 证券代码（单一证券时回填） */
  stock_code?: string | null;
  created_at?: string | null;
}

// ── 白名单主体详情（工商基础 / 上市信息 / 股东信息）──────────────────

/** wl_company_basic：工商基础信息 */
export interface WhitelistBasicInfo {
  subject_name: string;
  inner_code?: string | null;
  csrc_code?: string | null;
  short_name?: string | null;
  legal_person?: string | null;
  establish_date?: string | null;
  reg_capital?: string | null;
  reg_address?: string | null;
  credit_code?: string | null;
  company_status?: string | null;
  main_business?: string | null;
  source_file?: string | null;
  imported_at?: string | null;
  /** 未映射表头的兜底字段 */
  extra?: Record<string, any>;
}

/** wl_listing_info：上市信息（同一企业可能多只证券） */
export interface WhitelistListingInfo {
  id: number;
  subject_name: string;
  company_name?: string | null;
  stock_code?: string | null;
  stock_short_name?: string | null;
  exchange?: string | null;
  /** 归一后的展示文案（源状态码映射） */
  list_status?: string | null;
  /** 源数据原始状态码 */
  list_status_raw?: string | null;
  list_date?: string | null;
  inner_code?: string | null;
  source_file?: string | null;
  extra?: Record<string, any>;
}

/** wl_shareholder：股东信息 */
export interface WhitelistShareholderItem {
  id: number;
  holder_name?: string | null;
  /** 归一后的股东类型（源状态码映射：个人/机构/基金/其他） */
  holder_type?: string | null;
  /** 源数据原始类型码 */
  holder_type_raw?: string | null;
  report_date?: string | null;
  subscribe_ratio?: string | null;
  subscribe_amount?: string | null;
  paid_amount?: string | null;
  inner_code?: string | null;
  source_file?: string | null;
  extra?: Record<string, any>;
}

export interface WhitelistDetailResponse {
  success: boolean;
  error?: string;
  whitelist?: {
    id: number;
    subject_name: string;
    subject_type?: string | null;
    inner_code?: string | null;
    stock_code?: string | null;
    weight?: number | null;
    sampled_times?: number;
    last_checked_at?: string | null;
    reason?: string | null;
    source?: string | null;
    status?: number | null;
  };
  /** 未导入该主体工商数据时为 null */
  basic?: WhitelistBasicInfo | null;
  listings?: WhitelistListingInfo[];
  /** 上市信息去重后的总条数（列表最多返回 50 条） */
  listings_total?: number;
  shareholders?: {
    total: number;
    page: number;
    pageSize: number;
    items: WhitelistShareholderItem[];
  };
}

export interface WhitelistShareholderPage {
  success: boolean;
  error?: string;
  total: number;
  page: number;
  pageSize: number;
  items: WhitelistShareholderItem[];
}

export interface ListResponse<T> {
  total: number;
  data: T[];
}

/** 黑名单列表响应：附带全量风险等级分布（卡片五档合计=表格总数，不受分页影响） */
export interface BlacklistListResponse extends ListResponse<BlacklistItem> {
  level_stats?: Record<string, number>;
}

export const governanceListApi = {
  // ── 黑名单 ──
  blacklist: (params: Record<string, any>) =>
    request<BlacklistListResponse>('/api/v1/governance/list/blacklist', { params }),
  createBlacklist: (data: Record<string, any>) =>
    request<{ success: boolean; id: number }>('/api/v1/governance/list/blacklist', {
      method: 'POST',
      data,
    }),
  updateBlacklist: (id: number, data: Record<string, any>) =>
    request<{ success: boolean }>(`/api/v1/governance/list/blacklist/${id}`, {
      method: 'PUT',
      data,
    }),
  deleteBlacklist: (id: number) =>
    request<{ success: boolean }>(`/api/v1/governance/list/blacklist/${id}`, {
      method: 'DELETE',
    }),
  blacklistExportUrl: (params: Record<string, any>) =>
    `/api/v1/governance/list/blacklist/export?${new URLSearchParams(params).toString()}`,

  // ── 白名单 ──
  whitelist: (params: Record<string, any>) =>
    request<ListResponse<WhitelistItem>>('/api/v1/governance/list/whitelist', { params }),
  createWhitelist: (data: Record<string, any>) =>
    request<{ success: boolean; id: number }>('/api/v1/governance/list/whitelist', {
      method: 'POST',
      data,
    }),
  updateWhitelist: (id: number, data: Record<string, any>) =>
    request<{ success: boolean }>(`/api/v1/governance/list/whitelist/${id}`, {
      method: 'PUT',
      data,
    }),
  deleteWhitelist: (id: number) =>
    request<{ success: boolean }>(`/api/v1/governance/list/whitelist/${id}`, {
      method: 'DELETE',
    }),
  /** 白名单主体详情：工商基础 + 上市信息 + 股东首屏（内码优先，名称兜底） */
  whitelistDetail: (id: number, params?: Record<string, any>) =>
    request<WhitelistDetailResponse>(`/api/v1/governance/list/whitelist/${id}/detail`, {
      params,
    }),
  /** 白名单主体股东信息分页（详情抽屉翻页） */
  whitelistShareholders: (id: number, params: Record<string, any>) =>
    request<WhitelistShareholderPage>(
      `/api/v1/governance/list/whitelist/${id}/shareholders`,
      { params },
    ),
  whitelistExportUrl: (params: Record<string, any>) =>
    `/api/v1/governance/list/whitelist/export?${new URLSearchParams(params).toString()}`,
  /** 黑名单主体详情：名单/分析属性 + 工商基础 + 上市信息 + 股东首屏 */
  blacklistDetail: (id: number, params?: Record<string, any>) =>
    request<BlacklistDetailResponse>(`/api/v1/governance/list/blacklist/${id}/detail`, {
      params,
    }),
  /** 黑名单主体股东信息分页（详情抽屉翻页） */
  blacklistShareholders: (id: number, params: Record<string, any>) =>
    request<WhitelistShareholderPage>(
      `/api/v1/governance/list/blacklist/${id}/shareholders`,
      { params },
    ),
  /** P5-2：从 workspace data/ 目录导入三张上市公司 Excel（全量刷新对应表） */
  importWhitelistExcel: (fileType: 'basic' | 'shareholder' | 'listing') =>
    request<{ success: boolean; rows?: number; error?: string }>(
      '/api/v1/governance/list/whitelist/import-excel',
      { method: 'POST', data: { file_type: fileType } },
    ),
  /** 白名单批量导入模板下载地址 */
  whitelistImportTemplateUrl: '/api/v1/governance/list/whitelist/import-template',
  /** 白名单 Excel 批量导入（multipart 上传，返回导入报告） */
  importWhitelistExcelFile: async (file: File) => {
    const form = new FormData();
    form.append('file', file);
    const res = await fetch('/api/v1/governance/list/whitelist/import', {
      method: 'POST',
      body: form,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data?.detail || `导入失败（HTTP ${res.status}）`);
    }
    return data as WhitelistImportResponse;
  },
  /** 黑名单批量导入模板下载地址 */
  blacklistImportTemplateUrl: '/api/v1/governance/list/blacklist/import-template',
  /** 黑名单 Excel 批量导入（multipart 上传，返回导入报告） */
  importBlacklistExcel: async (file: File) => {
    const form = new FormData();
    form.append('file', file);
    const res = await fetch('/api/v1/governance/list/blacklist/import', {
      method: 'POST',
      body: form,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data?.detail || `导入失败（HTTP ${res.status}）`);
    }
    return data as BlacklistImportResponse;
  },
};

// ── 黑名单批量导入结果 ────────────────────────────────────────────────

export interface BlacklistImportResponse {
  success: boolean;
  total: number;
  inserted: number;
  updated: number;
  failed: number;
  /** 文件内同名重复行数（已合并，不重复导入） */
  duplicates?: number;
  errors: { row: number; reason: string }[];
}

// ── 白名单批量导入结果 ────────────────────────────────────────────────

export interface WhitelistImportResponse {
  success: boolean;
  total: number;
  inserted: number;
  updated: number;
  failed: number;
  /** 文件内同名重复行数（已合并，不重复导入） */
  duplicates?: number;
  errors: { row: number; reason: string }[];
}

// ── 抽样（Phase 3 后端能力）──────────────────────────────────────────

export interface SamplingResultItem {
  id?: number;
  subject_id?: string | null;
  subject_name: string;
  subject_type?: string;
  /** 来源：black / white（联合抽样 preview/confirm 返回） */
  source_type?: string;
  risk_level?: number | null;
  weight?: number | null;
  probability?: number | null;
  selected_reason?: string | null;
}

export interface SamplingBatchItem {
  id: number;
  batch_no: string;
  sample_type: string;
  sample_method: string;
  params?: Record<string, any> | null;
  sample_count: number;
  status: string;
  created_by?: string | null;
  created_at?: string | null;
}

export interface BlacklistSamplingResponse {
  success: boolean;
  batch_id?: number;
  batch_no?: string;
  count?: number;
  quotas?: Record<string, number>;
  results?: SamplingResultItem[];
  error?: string;
}

export interface WhitelistSamplingResponse {
  success: boolean;
  batch_id?: number;
  batch_no?: string;
  count?: number;
  results?: SamplingResultItem[];
  error?: string;
}

// ── 联合抽样 + 当前样本库（P5-4）──────────────────────────────────────

export interface MixedSamplingResponse {
  success: boolean;
  black_count: number;
  white_count: number;
  total: number;
  sample_time: string;
  batch_no?: string;
  quotas?: Record<string, number>;
  results?: SamplingResultItem[];
  error?: string;
}

export interface SampleLibraryItem {
  id: number;
  subject_name: string;
  subject_type?: string | null;
  source_type: string;
  risk_level?: number | null;
  weight?: number | null;
  sample_reason?: string | null;
  sample_time?: string | null;
}

export interface SampleLibraryResponse {
  total: number;
  data: SampleLibraryItem[];
  stats: {
    black_count: number;
    white_count: number;
    sample_time: string | null;
    black_sample_time?: string | null;
    white_sample_time?: string | null;
  };
}

// ── 当前抽样样本库主体详情（与白/黑名单同口径）────────────────────────

export interface SampleLibraryDetailResponse {
  success: boolean;
  error?: string;
  sample?: {
    id: number;
    subject_name: string;
    subject_type?: string | null;
    source_type: string;
    risk_level?: number | null;
    weight?: number | null;
    sample_reason?: string | null;
    sample_time?: string | null;
  };
  resolved_inner_code?: string | null;
  basic?: WhitelistBasicInfo | null;
  listings?: WhitelistListingInfo[];
  listings_total?: number;
  shareholders?: {
    total: number;
    page: number;
    pageSize: number;
    items: WhitelistShareholderItem[];
  };
}

// ── 黑名单主体详情（与白名单一致：工商基础 / 上市信息 / 股东信息）──────

export interface BlacklistDetailResponse {
  success: boolean;
  error?: string;
  blacklist?: {
    id: number;
    subject_name: string;
    subject_type?: string | null;
    subject_id?: string | null;
    risk_level: number;
    risk_score?: number | null;
    reason?: string | null;
    source?: string | null;
    source_file?: string | null;
    status?: number | null;
    inner_code?: string | null;
    analysis_id?: string | null;
    event_id?: string | null;
    community_score?: number | null;
    transmission_score?: number | null;
    algorithm_version?: string | null;
    threshold_version?: string | null;
    evidence_summary?: string | null;
    check_count?: number;
    last_checked_at?: string | null;
    created_at?: string | null;
    updated_at?: string | null;
    /** 协同监管分析产出的全属性快照（图谱节点属性 + 分析信号） */
    source_attributes?: Record<string, any> | null;
  };
  /** 解析出的企业内码（名单字段 → 属性信用代码 → 工商表反查） */
  resolved_inner_code?: string | null;
  basic?: WhitelistBasicInfo | null;
  listings?: WhitelistListingInfo[];
  /** 上市信息去重后的总条数（列表最多返回 50 条） */
  listings_total?: number;
  shareholders?: {
    total: number;
    page: number;
    pageSize: number;
    items: WhitelistShareholderItem[];
  };
}

export const samplingApi = {
  blacklistSample: (data: Record<string, any>) =>
    request<BlacklistSamplingResponse>('/api/v1/governance/sampling/blacklist', {
      method: 'POST',
      data,
    }),
  whitelistSample: (data: Record<string, any>) =>
    request<WhitelistSamplingResponse>('/api/v1/governance/sampling/whitelist', {
      method: 'POST',
      data,
    }),
  /** 联合抽样：黑名单分级比例 + 白名单 PPS，覆盖刷新当前样本库 */
  sampleMixed: (data: Record<string, any>) =>
    request<MixedSamplingResponse>('/api/v1/governance/sampling/mixed', {
      method: 'POST',
      data,
    }),
  /** 抽样预览（dry-run）：计算候选不写库，供确认弹窗展示与剔除 */
  previewMixed: (data: Record<string, any>) =>
    request<MixedSamplingResponse>('/api/v1/governance/sampling/mixed/preview', {
      method: 'POST',
      data,
    }),
  /** 抽样确认导入：剔除后的最终样本覆盖刷新样本库 */
  confirmMixed: (data: Record<string, any>) =>
    request<MixedSamplingResponse>('/api/v1/governance/sampling/mixed/confirm', {
      method: 'POST',
      data,
    }),
  /** 当前监管样本库列表 + 统计 */
  sampleLibrary: (params: Record<string, any>) =>
    request<SampleLibraryResponse>('/api/v1/governance/sampling/library', { params }),
  /** 样本库主体详情：抽样信息 + 工商基础 + 上市信息 + 股东首屏 */
  sampleLibraryDetail: (id: number, params?: Record<string, any>) =>
    request<SampleLibraryDetailResponse>(`/api/v1/governance/sampling/library/${id}/detail`, {
      params,
    }),
  /** 样本库主体股东信息分页（详情抽屉翻页） */
  sampleLibraryShareholders: (id: number, params: Record<string, any>) =>
    request<WhitelistShareholderPage>(
      `/api/v1/governance/sampling/library/${id}/shareholders`,
      { params },
    ),
  batches: (params: Record<string, any>) =>
    request<ListResponse<SamplingBatchItem>>('/api/v1/governance/sampling/batches', { params }),
  batchResults: (batchId: number) =>
    request<ListResponse<SamplingResultItem>>(
      `/api/v1/governance/sampling/batches/${batchId}/results`,
    ),
};
