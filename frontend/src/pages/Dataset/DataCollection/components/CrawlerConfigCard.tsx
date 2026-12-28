/**
 * 采集配置卡片 — 按数据域差异化表单
 *
 * 新闻舆情（sina）：日期范围 + 关键词（可自由输入）+ 公司过滤（折叠）+ 每关键词页数
 * 风险事件（risk_event_exchange）：日期范围 + 交易所来源多选（空=默认三所）
 *   + 每来源页数 + 无头开关 + 可选证券代码/简称过滤
 * 投研投顾（invest）：数据来源多选（空=全部）+ 最大页数 + 抓取深度
 */

import {
  App,
  Button,
  Col,
  Collapse,
  DatePicker,
  Form,
  InputNumber,
  Row,
  Select,
  Switch,
} from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import React, { useMemo } from 'react';

import {
  DEFAULT_DATE_WINDOW_DAYS,
  NEWS_DEFAULT_KEYWORDS,
  NEWS_KEYWORD_OPTIONS,
  RISK_DEFAULT_DATE_WINDOW_DAYS,
  RISK_DEFAULT_SOURCES,
  RISK_KEYWORD_OPTIONS,
} from '../constants';
import { useDatasetCrawl } from '../hooks/useDatasetCrawl';
import { useDatasetCollectionStore } from '../store';
import type {
  DatasetCrawlConfig,
  DatasetDomainKey,
  InvestSourceOption,
  RiskEventSourceOption,
} from '../types';

interface FormValues {
  dateRange?: [Dayjs | null, Dayjs | null] | null;
  keywords?: string[];
  companyKeywords?: string[];
  companyMatchScope?: 'title' | 'title_body';
  maxPages?: number;
  maxDepth?: number;
  sources?: string[];
  headless?: boolean;
}

interface Props {
  domain: DatasetDomainKey;
  crawlerLabel: string;
  investSources: InvestSourceOption[];
  riskEventSources: RiskEventSourceOption[];
  onStarted?: () => void;
}

const CrawlerConfigCard: React.FC<Props> = ({
  domain,
  crawlerLabel,
  investSources,
  riskEventSources,
  onStarted,
}) => {
  const { message } = App.useApp();
  const [form] = Form.useForm<FormValues>();
  const { startCrawl, isRunning } = useDatasetCrawl(domain);
  const storedConfig = useDatasetCollectionStore((s) => s.runs[domain]?.config);
  const [submitting, setSubmitting] = React.useState(false);

  const isNews = domain === 'news_sentiment';
  const isRisk = domain === 'risk_event';
  const isResearch = domain === 'research_advisory';

  const initialValues: FormValues = useMemo(() => {
    const cfg = storedConfig;
    return {
      dateRange:
        cfg?.dateStart && cfg?.dateEnd
          ? [dayjs(cfg.dateStart), dayjs(cfg.dateEnd)]
          : isResearch
            ? null
            : isRisk
              ? [
                  dayjs().subtract(RISK_DEFAULT_DATE_WINDOW_DAYS, 'day'),
                  dayjs(),
                ]
              : [dayjs().subtract(DEFAULT_DATE_WINDOW_DAYS, 'day'), dayjs()],
      keywords: cfg?.keywords?.length
        ? cfg.keywords
        : isNews
          ? [...NEWS_DEFAULT_KEYWORDS]
          : [],
      companyKeywords: cfg?.companyKeywords ?? [],
      companyMatchScope: cfg?.companyMatchScope ?? 'title_body',
      maxPages: cfg?.maxPages ?? (isResearch ? 3 : isRisk ? 3 : 1),
      maxDepth: cfg?.maxDepth ?? 2,
      sources: cfg?.sources ?? (isRisk ? [...RISK_DEFAULT_SOURCES] : []),
      headless: cfg?.headless ?? true,
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [domain]);

  const handleSubmit = async (values: FormValues) => {
    const config: DatasetCrawlConfig = {
      keywords: values.keywords ?? [],
      dateStart: values.dateRange?.[0]
        ? values.dateRange[0].format('YYYY-MM-DD')
        : '',
      dateEnd: values.dateRange?.[1]
        ? values.dateRange[1].format('YYYY-MM-DD')
        : '',
      companyKeywords: values.companyKeywords ?? [],
      companyMatchScope: values.companyMatchScope ?? 'title_body',
      maxPages: values.maxPages ?? 1,
      maxDepth: isResearch ? values.maxDepth : undefined,
      sources: isResearch || isRisk ? (values.sources ?? []) : [],
      headless: isRisk ? (values.headless ?? true) : undefined,
    };

    if (isNews && config.keywords.length === 0) {
      message.warning('请至少填写一个检索关键词');
      return;
    }
    if ((isResearch || isRisk) && (config.maxPages ?? 0) < 1) {
      message.warning('最大页数至少为 1');
      return;
    }

    setSubmitting(true);
    try {
      await startCrawl(config);
      onStarted?.();
    } finally {
      setSubmitting(false);
    }
  };

  const newsKeywordOptions = NEWS_KEYWORD_OPTIONS.map((k) => ({
    label: k,
    value: k,
  }));
  const riskKeywordOptions = RISK_KEYWORD_OPTIONS.map((k) => ({
    label: k,
    value: k,
  }));

  return (
    <Form<FormValues>
      form={form}
      layout="vertical"
      onFinish={handleSubmit}
      initialValues={initialValues}
    >
      <Row gutter={12}>
        {(isNews || isRisk) && (
          <Col span={24}>
            <Form.Item
              label="日期范围"
              name="dateRange"
              rules={[{ required: true, message: '请选择日期范围' }]}
              extra={
                isRisk
                  ? '按公告发布日期筛选；交易所列表为倒序，整页早于起始日自动停止'
                  : '新闻按发布时间筛选；结果整页早于起始日自动停止'
              }
            >
              <DatePicker.RangePicker
                style={{ width: '100%' }}
                allowEmpty={[false, false]}
              />
            </Form.Item>
          </Col>
        )}

        {isNews && (
          <Col span={24}>
            <Form.Item
              label="检索关键词"
              name="keywords"
              rules={[
                { required: true, message: '请至少输入或选择一个关键词' },
              ]}
              extra="可输入自定义关键词后回车，每个关键词作为一个采集子阶段"
            >
              <Select
                mode="tags"
                options={newsKeywordOptions}
                placeholder="输入关键词后回车，或从下拉选择"
                tokenSeparators={[',']}
              />
            </Form.Item>
          </Col>
        )}

        {isRisk && (
          <Col span={24}>
            <Form.Item
              label="交易所来源"
              name="sources"
              extra={
                riskEventSources.length
                  ? '不选 = 默认上交所/深交所/北交所；每个来源作为一个采集子阶段（Selenium 浏览器化采集）'
                  : '正在加载来源列表…'
              }
            >
              <Select
                mode="multiple"
                options={riskEventSources.map((s) => ({
                  label: s.label,
                  value: s.name,
                }))}
                placeholder="选择交易所来源（空 = 默认三所）"
              />
            </Form.Item>
          </Col>
        )}

        {isResearch && (
          <Col span={24}>
            <Form.Item
              label="数据来源"
              name="sources"
              extra={
                investSources.length
                  ? '不选 = 全部来源；每个来源作为一个采集子阶段'
                  : '正在加载来源列表…'
              }
            >
              <Select
                mode="multiple"
                options={investSources.map((s) => ({
                  label: `${s.label}（${s.allowedDomains.join(' / ')}）`,
                  value: s.name,
                }))}
                placeholder="选择要抓取的数据来源（空 = 全部）"
              />
            </Form.Item>
          </Col>
        )}

        <Col span={12}>
          <Form.Item
            label={
              isResearch
                ? '最大页数（每来源）'
                : isRisk
                  ? '最大页数（每来源）'
                  : '最大页数（每关键词）'
            }
            name="maxPages"
            rules={[{ required: true, message: '请填写页数' }]}
          >
            <InputNumber min={1} max={200} style={{ width: '100%' }} />
          </Form.Item>
        </Col>

        {isRisk && (
          <Col span={12}>
            <Form.Item
              label="浏览器无头模式"
              name="headless"
              extra="关闭可弹出浏览器窗口便于排错；采集较慢"
              valuePropName="checked"
            >
              <Switch />
            </Form.Item>
          </Col>
        )}

        {isResearch && (
          <Col span={12}>
            <Form.Item
              label="抓取深度"
              name="maxDepth"
              extra="从起始页向内跟随链接的层级"
            >
              <InputNumber min={1} max={5} style={{ width: '100%' }} />
            </Form.Item>
          </Col>
        )}
      </Row>

      {isRisk && (
        <Collapse
          ghost
          items={[
            {
              key: 'stockcode',
              label: '证券代码/简称过滤（可选）',
              children: (
                <Form.Item
                  label="关键词"
                  name="keywords"
                  extra="如 600519、万科；留空 = 不限证券（采集全部纪律处分/监管问询公告）"
                  style={{ marginBottom: 0 }}
                >
                  <Select
                    mode="tags"
                    options={riskKeywordOptions}
                    placeholder="输入证券代码或简称后回车"
                    tokenSeparators={[',']}
                  />
                </Form.Item>
              ),
            },
          ]}
        />
      )}

      {isNews && (
        <Collapse
          ghost
          items={[
            {
              key: 'company',
              label: '公司二次过滤（可选）',
              children: (
                <>
                  <Form.Item
                    label="公司关键词"
                    name="companyKeywords"
                    extra="如 万科、600519；为空 = 不限公司"
                    style={{ marginBottom: 8 }}
                  >
                    <Select
                      mode="tags"
                      placeholder="输入公司名称或股票代码后回车"
                      tokenSeparators={[',']}
                    />
                  </Form.Item>
                  <Form.Item
                    label="匹配范围"
                    name="companyMatchScope"
                    style={{ marginBottom: 0 }}
                  >
                    <Select
                      options={[
                        { label: '标题或正文命中', value: 'title_body' },
                        { label: '仅标题命中', value: 'title' },
                      ]}
                    />
                  </Form.Item>
                </>
              ),
            },
          ]}
        />
      )}

      <div
        style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 8 }}
      >
        <Button
          type="primary"
          htmlType="submit"
          loading={submitting || isRunning}
          disabled={isRunning}
        >
          {isRunning ? '采集进行中…' : `开始采集（${crawlerLabel}）`}
        </Button>
      </div>
    </Form>
  );
};

export default CrawlerConfigCard;
