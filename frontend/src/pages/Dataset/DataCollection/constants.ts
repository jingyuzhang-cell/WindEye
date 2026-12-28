/**
 * 多领域数据采集 — 静态常量与默认值
 * 域元数据以 GET /api/v1/dataset/domains 为准，这里只放表单默认值与候选项。
 */

import type { DatasetCrawlConfig, DatasetDomainKey } from './types';

/** 四个数据域（Tab 顺序） */
export const DATASET_DOMAIN_ORDER: DatasetDomainKey[] = [
  'news_sentiment',
  'risk_event',
  'research_advisory',
  'regulation',
];

export const DOMAIN_LABELS: Record<DatasetDomainKey, string> = {
  news_sentiment: '新闻舆情',
  risk_event: '风险事件',
  research_advisory: '投研投顾',
  regulation: '法律法规',
};

/** 新闻舆情：默认关键词（与新浪爬虫脚本默认一致） */
export const NEWS_DEFAULT_KEYWORDS = [
  '亏损',
  '业绩预亏',
  '澄清',
  '传闻',
  '质疑',
  '举报',
  '虚假陈述',
  '实控人',
  '董事长',
  '高管',
];

/** 新闻舆情：候选关键词池（原脚本全部备选，供下拉选择） */
export const NEWS_KEYWORD_OPTIONS = [
  ...NEWS_DEFAULT_KEYWORDS,
  '立案',
  '调查',
  '处罚',
  '违规',
  '违法',
  '警示函',
  '监管函',
  '问询函',
  '诉讼',
  '仲裁',
  '被执行',
  '失信',
  '债务',
  '违约',
  '逾期',
  '业绩暴雷',
  '退市',
  'ST',
  '停牌核查',
  '异常波动',
  '风险提示',
  '造假',
  '财务造假',
  '减持',
  '质押',
  '冻结',
  '安全事故',
  '事故',
  '产品召回',
  '质量问题',
  '环保处罚',
  '数据泄露',
];

/** 风险事件：可选证券代码/简称过滤候选（交易所爬虫按来源采集，留空 = 不限证券） */
export const RISK_DEFAULT_KEYWORDS: string[] = [];
export const RISK_KEYWORD_OPTIONS = [
  '风险提示',
  '退市整理期',
  '终止上市',
  '立案调查',
  '监管函',
  '问询函',
  '警示函',
  '业绩预亏',
  '债务违约',
  '违规担保',
  '资金占用',
  '股权冻结',
];

/** 风险事件：默认交易所来源（与后端 build_stages 默认一致，不含 csrc） */
export const RISK_DEFAULT_SOURCES = ['sse', 'szse', 'bse'];

/** 最近 N 天默认日期窗口 */
export const DEFAULT_DATE_WINDOW_DAYS = 7;

/**
 * 风险事件默认日期窗口（天数）。
 * 交易所纪律处分/监管措施公告稀疏（每所每月数条），7 天窗口常命中 0 条，
 * 默认放宽到 180 天，保证默认参数下即能采到真实文件。
 */
export const RISK_DEFAULT_DATE_WINDOW_DAYS = 180;

/** 各域默认采集配置 */
export function defaultConfigFor(domain: DatasetDomainKey): DatasetCrawlConfig {
  const today = new Date();
  const start = new Date(
    today.getTime() - DEFAULT_DATE_WINDOW_DAYS * 24 * 3600 * 1000,
  );
  const riskStart = new Date(
    today.getTime() - RISK_DEFAULT_DATE_WINDOW_DAYS * 24 * 3600 * 1000,
  );
  const fmt = (d: Date) => d.toISOString().slice(0, 10);

  switch (domain) {
    case 'news_sentiment':
      return {
        keywords: [...NEWS_DEFAULT_KEYWORDS],
        dateStart: fmt(start),
        dateEnd: fmt(today),
        companyKeywords: [],
        companyMatchScope: 'title_body',
        maxPages: 1,
        sources: [],
      };
    case 'risk_event':
      return {
        keywords: [...RISK_DEFAULT_KEYWORDS],
        dateStart: fmt(riskStart),
        dateEnd: fmt(today),
        companyKeywords: [],
        companyMatchScope: 'title_body',
        maxPages: 3,
        sources: [...RISK_DEFAULT_SOURCES],
        headless: true,
      };
    case 'research_advisory':
      return {
        keywords: [],
        dateStart: '',
        dateEnd: '',
        companyKeywords: [],
        companyMatchScope: 'title_body',
        maxPages: 3,
        maxDepth: 2,
        sources: [],
      };
    default:
      return {
        keywords: [],
        dateStart: '',
        dateEnd: '',
        companyKeywords: [],
        companyMatchScope: 'title_body',
        maxPages: 1,
        sources: [],
      };
  }
}

/** 页面提示文案 */
export const HINTS = {
  csvIndex:
    '爬虫每次运行会重写当次的 CSV 索引（公告索引.csv / 新闻索引.csv）；' +
    '重跑旧参数时历史文件会被跳过保留，但旧记录不再出现在本次索引中。',
  regulationNoCrawler: '该域仅支持手动导入文件，不提供爬虫采集。',
};
