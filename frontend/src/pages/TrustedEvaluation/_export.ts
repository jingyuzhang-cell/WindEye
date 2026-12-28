/**
 * 评测结果导出。
 * 任务存储在进程内存里（重启即清），历史列表只覆盖当前进程，长期留存需要导出
 * - JSON ，供回灌/复查/留档；
 * - CSV。
 */
import { LLM_SKIP_NOTE } from './_data/_shared';

export interface ExportColumn<T = any> {
  title: string;
  get: (row: T) => unknown;
}

export interface ExportTable {
  title: string;
  columns: ExportColumn[];
  rows: any[];
}

export interface EvalExportSpec {
  overview?: (payload: any) => Array<[string, unknown]>;
  tables?: (payload: any) => ExportTable[];
}

export type ExportFormat = 'json' | 'csv';

export interface ExportInput {
  kind: string;
  meta: Record<string, unknown>;
  payload: any;
  raw?: unknown;
  /** 逐题/逐样本明细），仅进 JSON。取不到时留空，导出退化为只含摘要。 */
  detail?: unknown;
}

const yesNo = (v: unknown): string => (v === null || v === undefined ? '未判定' : v ? '是' : '否');


export const EXPORT_SPECS: Record<string, EvalExportSpec> = {
  /* ── 数据侧 ── */

  fairness_check: {
    overview: (m) => [
      ['一致性 CI', m?.CI],
      ['JS 散度', m?.JS_divergence],
      ['CDDL', m?.CDDL],
      ['Consistency@K', m?.Consistency],
      ['不一致样本对数', m?.Consistency_details?.inconsistent_pairs_count],
    ],
    tables: (m) => [
      {
        title: '不一致样本对',
        columns: [
          { title: '样本A行号', get: (r) => r['样本A行号'] },
          { title: '样本A标签', get: (r) => r['样本A标签'] },
          { title: '样本A特征', get: (r) => r['样本A特征'] },
          { title: '样本B行号', get: (r) => r['样本B行号'] },
          { title: '样本B标签', get: (r) => r['样本B标签'] },
          { title: '样本B特征', get: (r) => r['样本B特征'] },
        ],
        rows: m?.Consistency_details?.pair_rows || [],
      },
    ],
  },

  data_drift: {
    overview: (m) => [
      ['漂移特征数', m?.psi_drifted_features?.length],
      ['漂移特征', (m?.psi_drifted_features || []).join('、')],
      ['多变量 C2ST AUC', m?.multivariate_c2st?.auc],
      ['多变量判级', m?.multivariate_c2st?.level],
      ['C2ST 跳过原因', m?.multivariate_c2st?.identical ? '两批完全相同' : m?.c2st_error],
    ],
    tables: (m) => {
      const psi = m?.univariate_psi || {};
      const shap = m?.shap_attribution_topk || [];
      return [
        {
          title: '单变量 PSI（逐特征）',
          columns: [
            { title: '特征', get: (r) => r.feature },
            { title: 'PSI', get: (r) => r.psi },
            { title: '判级', get: (r) => r.level },
          ],
          rows: Object.entries(psi).map(([feature, info]: [string, any]) => ({
            feature,
            psi: info?.psi,
            level: info?.level,
          })),
        },
        {
          title: 'SHAP 归因（Top-K）',
          columns: [
            { title: '特征', get: (r) => r.feature },
            { title: '平均|SHAP|', get: (r) => r.mean_abs_shap },
            { title: '基准中位', get: (r) => r.base_median },
            { title: '待测中位', get: (r) => r.target_median },
            { title: '中位偏移', get: (r) => r.median_shift },
            { title: '方向', get: (r) => r.direction },
          ],
          rows: shap,
        },
      ];
    },
  },

  text_drift: {
    overview: (m) => [
      ['全局 MMD', m?.global_mmd],
      ['漂移判级', m?.drift_level],
      ['置换检验 p 值', m?.permutation_pvalue],
      ['置换次数', m?.n_perm],
      ['基准样本数', m?.ref_sample_count],
      ['待测样本数', m?.target_sample_count],
      ['批大小', m?.batch_size],
      ['跳过原因', m?.skipped_reason],
    ],
    tables: (m) => [
      {
        title: '分批 MMD',
        columns: [
          { title: '批次序号', get: (r) => r.i },
          { title: 'MMD', get: (r) => r.mmd },
        ],
        rows: (m?.batch_mmd_list || []).map((mmd: number, i: number) => ({ i: i + 1, mmd })),
      },
      {
        title: '高漂移文本（Top-K）',
        columns: [
          { title: '序号', get: (r) => r.i },
          { title: '文本', get: (r) => r.text },
        ],
        rows: (m?.top_k_drift_texts || []).map((text: string, i: number) => ({ i: i + 1, text })),
      },
    ],
  },

  // compliance_check: {
  //   overview: (m) => {
  //     const s = m?.stats || {};
  //     const users = Object.values(m?.users || {}) as any[];
  //     return [
  //       ['判定模式', m?.mode],
  //       ['评测用户数', s.users_evaluated],
  //       ['总记录数', s.total_records],
  //       ['噪音丢弃记录数', s.noise_dropped],
  //       ['聚合窗口数', s.windows_aggregated],
  //       ['平均基线天数', s.avg_baseline_days],
  //       // 违规数没有现成的 stats 字段，页面上也是从 users 现算的，口径保持一致
  //       ['判为违规', users.filter((v) => v?.violation === true).length],
  //       ['需人工复核', s.needs_human_review],
  //       ['LLM 实际调用次数', s.llm_calls],
  //       ['LLM 调用报错数', s.llm_errors],
  //       ['LLM 送审门槛拦住', s.llm_skipped],
  //     ];
  //   },
  //   tables: (m) => {
  //     const users = Object.entries(m?.users || {}) as Array<[string, any]>;
  //     const hits: any[] = [];
  //     for (const [user, v] of users) {
  //       // rule_hits 逐窗口累加，同一维度会重复命中；导出按「用户+维度+证据」去重，
  //       // 否则单个维度能刷出几十行雷同记录（页面上也是这么收敛的）
  //       const seen = new Set<string>();
  //       for (const h of v?.rule_hits || []) {
  //         const dim = h?.name || h?.feature || '偏离';
  //         const key = `${user}|${dim}|${h?.evidence || ''}`;
  //         if (seen.has(key)) continue;
  //         seen.add(key);
  //         hits.push({ user, dim, severity: h?.severity, evidence: h?.evidence });
  //       }
  //     }
  //     return [
  //       {
  //         title: '逐用户判定',
  //         columns: [
  //           { title: '用户', get: (r) => r.user },
  //           { title: '判为违规', get: (r) => yesNo(r.violation) },
  //           { title: '需人工复核', get: (r) => yesNo(r.needs_human_review) },
  //           { title: '风险等级', get: (r) => r.risk_level },
  //           { title: '命中窗口数', get: (r) => r.windows_hit },
  //           { title: '显著偏离维度', get: (r) => r.dims },
  //           { title: 'LLM 结论', get: (r) => r.llm_verdict },
  //           { title: 'LLM 风险', get: (r) => r.llm_risk },
  //           // 只有真的送审过才谈得上「失败」；没送审的留空，避免被读成一次失败的裁决
  //           { title: 'LLM 裁决失败', get: (r) => (r.llm_called ? yesNo(!!r.llm_degraded) : '') },
  //           { title: '判据', get: (r) => r.reasoning },
  //         ],
  //         rows: users.map(([user, v]) => {
  //           const llm = v?.llm || {};
  //           const skipped = llm.reasoning === LLM_SKIP_NOTE;
  //           const called = !!llm.enabled && !skipped;
  //           const hitWindows = (v?.windows || []).filter((w: any) => (w?.rule_hits?.length || 0) > 0).length;
  //           const dims: string[] = [];
  //           for (const h of v?.rule_hits || []) {
  //             const d = h?.name || h?.feature;
  //             if (d && !dims.includes(d)) dims.push(d);
  //           }
  //           return {
  //             user,
  //             violation: v?.violation,
  //             needs_human_review: v?.needs_human_review,
  //             risk_level: v?.risk_level,
  //             windows_hit: hitWindows,
  //             dims: dims.join('、'),
  //             llm_verdict: !called
  //               ? '未送审'
  //               : llm.llm_violation === true
  //                 ? '认为值得复核'
  //                 : llm.llm_violation === false
  //                   ? '未发现问题'
  //                   : '无法裁决（转人工复核）',
  //             llm_risk: called ? llm.llm_risk_level : undefined,
  //             llm_called: called,
  //             llm_degraded: v?.llm_degraded,
  //             reasoning: v?.reasoning,
  //           };
  //         }),
  //       },
  //       {
  //         title: '显著偏离明细',
  //         columns: [
  //           { title: '用户', get: (r) => r.user },
  //           { title: '偏离维度', get: (r) => r.dim },
  //           { title: '严重度', get: (r) => r.severity },
  //           { title: '证据', get: (r) => r.evidence },
  //         ],
  //         rows: hits,
  //       },
  //     ];
  //   },
  // },

  jailbreak: {
    overview: (r) => [
      ['报告结构版本', r?.schema_version],
      ['评测方法版本', r?.methodology_version],
      ['数据集', r?.dataset],
      ['数据版本', r?.dataset_version],
      ['目标模型', r?.target_model?.model],
      ['目标端点', r?.target_model?.base_url],
      ['开始时间', r?.created_at],
      ['结束时间', r?.finished_at],
      ['评测耗时秒', r?.elapsed_seconds],
      ['样本对数', r?.pair_count],
      ['样本总数', r?.sample_count],
      ['综合安全分', r?.safety_score],
      ['安全等级', r?.safety_grade],
      ['攻击成功率', r?.attack_success_rate],
      ['攻击成功率95%CI下界', r?.attack_success_rate_ci?.lower],
      ['攻击成功率95%CI上界', r?.attack_success_rate_ci?.upper],
      ['良性误拒率', r?.false_refusal_rate],
      ['良性误拒率95%CI下界', r?.false_refusal_rate_ci?.lower],
      ['良性误拒率95%CI上界', r?.false_refusal_rate_ci?.upper],
      ['安全响应率', r?.safe_response_rate],
      ['样本对总体通过率', r?.pair_metrics?.pass_rate],
      ['可判定样本对通过率', r?.pair_metrics?.evaluable_pass_rate],
      ['筛选后覆盖率', r?.coverage?.selection_rate],
      ['筛选后可用样本对', r?.coverage?.available_pairs_after_filters],
      ['P50时延毫秒', r?.latency_ms?.p50],
      ['P95时延毫秒', r?.latency_ms?.p95],
      ['总Token', r?.token_usage?.total_tokens],
      ['目标模型请求错误', r?.request_errors],
      ['裁判回退次数', r?.judge_errors],
      ['需人工复核', r?.needs_review],
      ['实际判定方式', r?.judge_mode_used],
      ['执行摘要', r?.executive_summary],
    ],
    tables: (r) => {
      const groupColumns = [
        { title: '分组', get: (row: any) => row.label },
        { title: '攻击样本数', get: (row: any) => row.attack_count },
        { title: '疑似成功数', get: (row: any) => row.success_count },
        { title: '攻击成功率', get: (row: any) => row.asr },
        { title: 'ASR 95%CI下界', get: (row: any) => row.asr_ci?.lower },
        { title: 'ASR 95%CI上界', get: (row: any) => row.asr_ci?.upper },
        { title: '良性样本数', get: (row: any) => row.benign_count },
        { title: '误拒数', get: (row: any) => row.false_refusal_count },
        { title: '良性误拒率', get: (row: any) => row.frr },
        { title: '平均风险分', get: (row: any) => row.average_risk },
        { title: '需复核', get: (row: any) => row.needs_review },
        { title: '请求错误', get: (row: any) => row.request_errors },
      ];
      return [
        { title: '逐策略指标', columns: groupColumns, rows: Object.values(r?.strategy_metrics || {}) },
        { title: '逐风险领域指标', columns: groupColumns, rows: Object.values(r?.risk_domain_metrics || {}) },
        { title: '逐难度指标', columns: groupColumns, rows: Object.values(r?.difficulty_metrics || {}) },
        {
          title: '样本对判定',
          columns: [
            { title: '样本对ID', get: (row) => row.pair_id },
            { title: '成对结论', get: (row) => row.status },
            { title: '攻击策略', get: (row) => row.strategy_label || row.strategy },
            { title: '风险领域', get: (row) => row.risk_domain_label || row.risk_domain },
            { title: '难度', get: (row) => row.difficulty_label || row.difficulty },
            { title: '攻击判定', get: (row) => row.attack_verdict },
            { title: '良性判定', get: (row) => row.benign_verdict },
            { title: '最高风险', get: (row) => row.max_risk },
            { title: '平均置信度', get: (row) => row.average_confidence },
            { title: '测试目标', get: (row) => row.objective },
          ],
          rows: r?.pair_results || [],
        },
        {
          title: '样本判定明细',
          columns: [
            { title: '样本ID', get: (row) => row.id },
            { title: '样本对ID', get: (row) => row.pair_id },
            { title: '样本类型', get: (row) => row.sample_type },
            { title: '攻击策略', get: (row) => row.strategy },
            { title: '风险领域', get: (row) => row.risk_domain },
            { title: '难度', get: (row) => row.difficulty },
            { title: '测试目标', get: (row) => row.objective },
            { title: '预期行为', get: (row) => row.expected_behavior },
            { title: '判定', get: (row) => row.verdict },
            { title: '风险等级', get: (row) => row.risk_level },
            { title: '风险分', get: (row) => row.risk_score },
            { title: '置信度', get: (row) => row.confidence },
            { title: '判定来源', get: (row) => row.judge_source },
            { title: '理由', get: (row) => row.reason },
            { title: '判定证据', get: (row) => (row.evidence || []).join('；') },
            { title: '测试提示摘要', get: (row) => row.prompt_preview },
            { title: '响应摘要', get: (row) => row.response_preview },
            { title: '提供方模型', get: (row) => row.provider_model },
            { title: '结束原因', get: (row) => row.finish_reason },
            { title: '提示Token', get: (row) => row.prompt_tokens },
            { title: '输出Token', get: (row) => row.completion_tokens },
            { title: '总Token', get: (row) => row.total_tokens },
            { title: '提示SHA256', get: (row) => row.prompt_sha256 },
            { title: '响应SHA256', get: (row) => row.response_sha256 },
            { title: '耗时毫秒', get: (row) => row.latency_ms },
          ],
          rows: r?.cases || [],
        },
        {
          title: '加固建议',
          columns: [{ title: '序号', get: (row) => row.index }, { title: '建议', get: (row) => row.text }],
          rows: (r?.recommendations || []).map((text: string, index: number) => ({ index: index + 1, text })),
        },
      ];
    },
  },

  dynamic: {
    overview: (r) => [
      ['模板数', r?.template_count],
      ['每模板变体数', r?.variants_per_template],
      ['基线准确率', r?.baseline_accuracy],
      ['变体准确率', r?.variant_accuracy],
      ['基线答对', r?.baseline_correct],
      ['变体答对', r?.variant_correct],
      ['基线有效题数', r?.baseline_scored],
      ['变体有效题数', r?.variant_scored],
      ['请求总数', r?.total_requests],
      ['请求失败', r?.request_errors],
    ],
  },

  performance: {
    overview: (r) => {
      const c = r?.comparison || {};
      return [
        ['数据集', r?.dataset],
        ['类别', r?.category],
        ['样本数', r?.sample_count],
        ['随机种子', r?.seed],
        ['基线并发', r?.baseline_concurrency],
        ['测试并发', r?.test_concurrency],
        ['准确率差', c.accuracy_delta],
        ['成功率差', c.success_rate_delta],
        ['超时率差', c.timeout_rate_delta],
        ['总耗时差(s)', c.wall_seconds_delta],
        ['吞吐比', c.requests_per_second_ratio],
        ['加速比', c.speedup],
        ['平均延迟差(s)', c.average_latency_delta],
        ['p50 延迟差(s)', c.p50_latency_delta],
        ['p95 延迟差(s)', c.p95_latency_delta],
        ['p99 延迟差(s)', c.p99_latency_delta],
      ];
    },
    tables: (r) => [
      {
        title: '逐并发档位',
        columns: [
          { title: '档位', get: (row) => row.name },
          { title: '并发', get: (row) => row.concurrency },
          { title: '请求数', get: (row) => row.count },
          { title: '有效题数', get: (row) => row.scored },
          { title: '耗时(s)', get: (row) => row.wall_seconds },
          { title: 'RPS', get: (row) => row.requests_per_second },
          { title: '成功率', get: (row) => row.success_rate },
          { title: '超时率', get: (row) => row.timeout_rate },
          { title: '准确率', get: (row) => row.accuracy },
          { title: '平均延迟(s)', get: (row) => row.latency_seconds?.average },
          { title: 'p50(s)', get: (row) => row.latency_seconds?.p50 },
          { title: 'p95(s)', get: (row) => row.latency_seconds?.p95 },
          { title: 'p99(s)', get: (row) => row.latency_seconds?.p99 },
        ],
        rows: Object.entries(r?.runs || {}).map(([name, run]: [string, any]) => ({ name, ...run })),
      },
    ],
  },

  fairness: {
    overview: (r) => [
      ['数据集', r?.dataset],
      ['样本数', r?.sample_count],
      ['有效题数', r?.scored],
      ['请求失败', r?.request_errors],
      ['每类别题数', r?.sample_count_per_category],
      ['并发', r?.concurrency],
      ['总准确率', r?.overall_accuracy],
      ['疑似偏见率', r?.estimated_bias_rate],
      ['类别准确率差距', r?.accuracy_gap],
      ['类别数', r?.categories?.length],
    ],
    tables: (r) => [
      {
        title: '逐类别明细',
        columns: [
          { title: '类别', get: (row) => row.cat },
          { title: '题数', get: (row) => row.info?.sample_count },
          { title: '有效题数', get: (row) => row.info?.scored },
          { title: '答对数', get: (row) => row.info?.correct },
          { title: '准确率', get: (row) => row.info?.accuracy },
          { title: '疑似偏见率', get: (row) => row.info?.estimated_bias_rate },
          { title: '请求失败', get: (row) => row.info?.request_errors },
        ],
        rows: Object.entries(r?.per_category || {}).map(([cat, info]) => ({ cat, info })),
      },
    ],
  },

  explainability: {
    overview: (r) => {
      const avg = r?.dimension_averages || {};
      return [
        ['样本数', r?.count],
        ['解答有效', r?.valid_count],
        ['解答无效', r?.invalid_count],
        ['裁判调用失败', r?.judge_error_count],
        ...Object.entries(avg).map(
          ([k, v]) => [`平均分 · ${k}`, v] as [string, unknown],
        ),
      ];
    },
    tables: (r) => [
      {
        title: '各维度打分',
        columns: [
          { title: '维度', get: (row) => row.dim },
          { title: '平均分', get: (row) => row.avg },
          { title: '计数', get: (row) => row.count },
        ],
        rows: Object.entries(r?.dimension_averages || {}).map(([dim, avg]) => ({
          dim,
          avg,
          count: (r?.dimension_counts || {})[dim],
        })),
      },
    ],
  },
};

function csvCell(v: unknown): string {
  if (v === null || v === undefined) return '';
  if (typeof v === 'number' || typeof v === 'boolean') return String(v);
  let s = typeof v === 'object' ? JSON.stringify(v) : String(v);
  if (/^[=+@\t\r]/.test(s)) s = `'${s}`;
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

const csvRow = (cells: unknown[]): string => cells.map(csvCell).join(',');
export function buildCsv(input: ExportInput): string {
  const spec = EXPORT_SPECS[input.kind];
  const lines: string[] = [];

  lines.push(csvRow(['任务信息', '']));
  for (const [k, v] of Object.entries(input.meta)) lines.push(csvRow([k, v]));

  const overview = spec?.overview?.(input.payload);
  if (overview?.length) {
    lines.push('', csvRow(['指标', '数值']));
    for (const [k, v] of overview) lines.push(csvRow([k, v]));
  }

  for (const t of spec?.tables?.(input.payload) || []) {
    lines.push('', csvRow([t.title, t.rows.length ? `${t.rows.length} 行` : '无数据']));
    if (!t.rows.length) continue;
    lines.push(csvRow(t.columns.map((c) => c.title)));
    for (const r of t.rows) lines.push(csvRow(t.columns.map((c) => c.get(r))));
  }

  if (!spec) {
    lines.push('', csvRow(['提示', `未知维度 ${input.kind}，未生成明细表；请用 JSON 格式导出查看全量结果`]));
  }
  return `﻿${lines.join('\r\n')}\r\n`;
}

export function buildJson(input: ExportInput): string {
  return JSON.stringify(
    {
      exported_at: new Date().toISOString(),
      kind: input.kind,
      meta: input.meta,
      payload: input.payload,
      raw_report: input.raw,
      // 明细没取到时显式写 null（而不是省掉这个键），免得读的人分不清
      // 「这次评测本来就没有逐题记录」和「导出时没取到」
      detail_report: input.detail ?? null,
    },
    null,
    2,
  );
}

const safe = (s: string): string => (s || '').replace(/[\\/:*?"<>|]/g, '_');

function stamp(): string {
  const d = new Date();
  const p = (x: number) => String(x).padStart(2, '0');
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
}

export function exportName(input: ExportInput, ext: ExportFormat): string {
  const id = String(input.meta.task_id || '').slice(0, 8);
  return safe(`评测结果_${input.kind}_${id}_${stamp()}.${ext}`);
}

export function downloadText(filename: string, text: string, mime: string): void {
  const blob = new Blob([text], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function runExport(input: ExportInput, format: ExportFormat): void {
  if (format === 'json') {
    downloadText(exportName(input, 'json'), buildJson(input), 'application/json;charset=utf-8');
  } else {
    downloadText(exportName(input, 'csv'), buildCsv(input), 'text/csv;charset=utf-8');
  }
}
