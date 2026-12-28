/**
 * 多领域微调指令集构建 — 静态常量与默认值
 * 域配置摘要以 GET /api/v1/instruction/domains 为准，这里只放顺序/标签/表单默认值。
 */

import type { InstructionDomainKey, PipelineConfig } from './types';

/** 四个数据域（Tab 顺序，与采集页一致） */
export const DOMAIN_ORDER: InstructionDomainKey[] = [
  'news_sentiment',
  'risk_event',
  'research_advisory',
  'regulation',
];

export const DOMAIN_LABELS: Record<InstructionDomainKey, string> = {
  news_sentiment: '新闻舆情',
  risk_event: '风险事件',
  research_advisory: '投研投顾',
  regulation: '法律法规',
};

/** 11 种批量增强策略中文名（与后端 _STRATEGY_LABELS 对齐） */
export const STRATEGY_LABELS: Record<string, string> = {
  mga: 'MGA风格转换',
  counterfactual: '反事实推理',
  synonym: '同义替换',
  paraphrase: '释义改写',
  negation: '否定变换',
  entity_replace: '实体替换',
  question_generation: '问题生成',
  back_translation: '回译',
  context_extension: '上下文扩展',
  difficulty_scaling: '难度调节',
  format_transform: '格式转换',
};

export const ALL_STRATEGIES = Object.keys(STRATEGY_LABELS);

/** 每文件默认最多处理分块数（成本护栏，与后端 DEFAULT_MAX_CHUNKS_PER_FILE 一致） */
export const DEFAULT_MAX_CHUNKS = 20;

/** 表单默认值（auto 模式参考值；关闭覆盖时这些值不下发） */
export function defaultConfig(): PipelineConfig {
  return {
    domain: 'auto',
    overrideParams: false,
    roundsPerChunk: 2,
    generationsPerChunk: 3,
    strategies: [...ALL_STRATEGIES],
    criticThreshold: 7.5,
    skipCritic: false,
    maxChunks: DEFAULT_MAX_CHUNKS,
  };
}

/** 实时样本流 / 日志上限 */
export const MAX_LIVE_SAMPLES = 200;
export const MAX_LOGS = 200;

/** 页面提示文案 */
export const HINTS = {
  overrideParams:
    '关闭时各文件使用其所属域的提示词配置（轮次/每块生成数/策略/Critic 阈值随域而异）；' +
    '开启后以下参数将覆盖所有文件的域配置。',
  maxChunks: '每文件本次最多处理的分块数（成本护栏，默认 20）；已处理的分块再次运行会自动跳过（断点续跑）。',
  estimate: (files: number, chunks: number, rounds: number, perChunk: number, skipCritic: boolean) =>
    `预计 API 调用 ≈ ${files} 文件 × ${chunks} 分块 × ${rounds} 轮 × (1 生成 + ${perChunk} × ` +
    `${skipCritic ? '1 增强' : '2 增强+Critic'}) = ${files * chunks * rounds * (1 + perChunk * (skipCritic ? 1 : 2))} 次` +
    '（实际分块数以分块预览为准；空结果纠偏与增强降级重试会增加少量调用）',
  resume: '断点续跑：已产生数据的分块会被记录，重复运行同一文件时自动跳过，不重复消耗 API。',
};
