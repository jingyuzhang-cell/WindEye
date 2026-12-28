import { ProCard } from '@ant-design/pro-components';
import { Alert, Button, Form, InputNumber, Select, Space, Tag, Typography } from 'antd';
import { useCallback, useEffect, useMemo, useState } from 'react';
import ReactECharts from 'echarts-for-react';
import type { EvalResult } from '@/services/trusted-evaluation/dataEval';
import { isTerminalStatus } from '@/services/trusted-evaluation/dataEval';
import { CsvSlot, EvalIntro, emptySlot, MetricCards, DataTaskProgressPanel } from '../_data/_components';
import type { MetricCardData } from '../_data/_components';
import { useDataEvalTask } from '../_data/_useDataEvalTask';
import { TaskHistoryPanel, usePinnedTask } from '../_history';
import { LEVEL_COLOR, levelColor } from '../_data/_shared';

const { Paragraph, Text } = Typography;

interface TextMeasurement {
  global_mmd?: number | null;
  drift_level?: string | null;
  permutation_pvalue?: number | null;
  n_perm?: number | null;
  batch_mmd_list?: number[];
  top_k_drift_texts?: string[];
  ref_sample_count?: number | null;
  target_sample_count?: number | null;
  batch_size?: number | null;
  skipped_reason?: string | null;
}

/** 结果区锚点 id：与数值漂移视图分开，避免两视图常驻挂载时 getElementById 串到对方。 */
const ANCHOR = 'drift-text-result';

/**
 * 文本漂移视图（漂移评测 · 文本页签）。外壳（页面标题/页签）由 ../Drift/index.tsx 提供。
 * `active` = 本页签是否为当前页签（两视图常驻挂载，只有当前页签该响应 ?task= 回看）。
 */
export function TextDriftView({ active = true }: { active?: boolean }) {
  const [refSlot, setRefSlot] = useState(emptySlot());
  const [targetSlot, setTargetSlot] = useState(emptySlot());
  const [textCol, setTextCol] = useState<string>();
  const [topDriftK, setTopDriftK] = useState(10);
  const [batchSize, setBatchSize] = useState(64);
  const [error, setError] = useState<string>();
  const [historyKey, setHistoryKey] = useState(0);
  const { task, submitting, submitError, start, cancel, reset, view } = useDataEvalTask(ANCHOR);

  const commonCols = useMemo(() => {
    const set = new Set(refSlot.columns);
    return targetSlot.columns.filter((c) => set.has(c));
  }, [refSlot.columns, targetSlot.columns]);

  const terminal = task ? isTerminalStatus(task.status) : false;
  const report = task && task.status === 'completed' ? (task.report as EvalResult | null) : null;
  const m = report?.measurement as TextMeasurement | undefined;

  // 从任务历史跳转进来（?task=<id>）时自动回读该任务并渲染。
  // active=false 的页签不响应，否则两个常驻视图会抢同一条任务、渲染到错误的页签上。
  const pinnedView = useCallback(
    async (taskId: string) => {
      try {
        await view(taskId);
      } catch (e: any) {
        setError(e?.message || '拉取任务结果失败');
      }
    },
    [view],
  );
  usePinnedTask(pinnedView, active);

  // 任务进入终态后让历史表刷新一次
  useEffect(() => {
    if (terminal) setHistoryKey((k) => k + 1);
  }, [terminal]); // eslint-disable-line react-hooks/exhaustive-deps

  const run = async () => {
    if (!refSlot.file || !targetSlot.file) {
      setError('请先上传基准与待测两个文本 CSV');
      return;
    }
    if (!textCol) {
      setError('请选择存放文本的列名');
      return;
    }

    const params: Record<string, unknown> = {
      text_col: textCol,
      top_drift_k: topDriftK,
      batch_size: batchSize,
      n_perm: 2000,
      encode_batch_size: 128,
    };

    setError(undefined);
    try {
      await start({
        evalDim: 'text_drift',
        params,
        files: { csv_ref: refSlot.file, csv_target: targetSlot.file },
      });
    } catch (e: any) {
      setError(e?.message || '评测失败');
    }
  };

  const pval = m?.permutation_pvalue;
  const pColor =
    pval == null ? undefined : pval <= 0.01 ? LEVEL_COLOR.red : pval <= 0.1 ? LEVEL_COLOR.yellow : LEVEL_COLOR.green;

  const metrics: MetricCardData[] = [
    {
      label: '全局 MMD 距离',
      value: m?.global_mmd,
      color: m?.drift_level ? levelColor(m.drift_level) : undefined,
      help: '最大均值差异（MMD）：把两批文本各自映射到向量空间后，比较两堆点的整体分布差距。取值 ≥0，越大说明基准与待测的语义分布差异越大；越接近 0 说明两堆语义相近（无漂移）。用多种核宽度（多核 RBF）综合衡量，比单一核更能捕捉不同粒度上的分布差异。',
    },
    {
      label: '置换检验 p 值',
      value: pval,
      color: pColor,
      help: '把基准与待测的文本标签随机打乱、反复重算 MMD，得到“假设两批语义相同”时的 MMD 分布；再看实际观测的 MMD 落在该分布的哪个位置。p 值越小，说明观测差异越不可能是偶然产生、漂移越显著。判定参考：p>0.10 无漂移；0.01<p≤0.10 轻微漂移；p≤0.01 显著漂移。',
    },
  ];

  return (
    <>
      <EvalIntro>
        比较基准与待测两批文本的差异。
      </EvalIntro>
      <ProCard title="评测输入" bordered style={{ marginBottom: 8 }}>
        <Space direction="vertical" style={{ width: '100%' }} size={0}>
          <CsvSlot
            label="基准文本 CSV（历史分布）"
            slot={refSlot}
            onChange={setRefSlot}
            tip="基准文本作为语义对照的参考分布（历史/训练期文本）。"
          />
          <CsvSlot
            label="待测文本 CSV（当前分布）"
            slot={targetSlot}
            onChange={setTargetSlot}
            tip="待测文本为要评估其语义是否偏离基准的文本（当前/新数据）。"
          />
        </Space>

        <Form layout="vertical" style={{ marginTop: 8 }}>
          <Space wrap size="large" align="start">
            <Form.Item
              label="文本列"
              required
              style={{ marginBottom: 4 }}
              tooltip="存放文本的列（以基准数据集的列名为准，待测数据集需包含同名列）。"
            >
              <Select
                placeholder="双方共有列中选择"
                style={{ width: 240 }}
                value={textCol}
                onChange={setTextCol}
                options={commonCols.map((c) => ({ label: c, value: c }))}
                showSearch
                disabled={commonCols.length === 0}
              />
            </Form.Item>
            <Form.Item
              label="Top-K 高漂移文本"
              style={{ marginBottom: 4 }}
              tooltip="在判定存在显著语义漂移时，输出语义偏移最大的前 K 条文本，用于定位漂移根源；无显著漂移时不会输出。"
            >
              <InputNumber min={1} max={200} value={topDriftK} onChange={(v) => setTopDriftK(Number(v) || 10)} />
            </Form.Item>
            <Form.Item
              label="分块大小"
              style={{ marginBottom: 4 }}
              tooltip="分块 MMD 溯源时每批文本条数：把待测文本按顺序切成批次，逐批计算该批与基准的语义距离（MMD），定位漂移集中出现的段落。"
            >
              <InputNumber min={16} max={1024} value={batchSize} onChange={(v) => setBatchSize(Number(v) || 64)} />
            </Form.Item>
          </Space>
          <Space wrap>
            {!task ? (
              <Button type="primary" onClick={run} loading={submitting} disabled={!refSlot.file || !targetSlot.file}>
                开始评测
              </Button>
            ) : null}
            {task && !terminal ? (
              <Button danger onClick={cancel} disabled={submitting}>
                取消任务
              </Button>
            ) : null}
            {task && terminal ? (
              <Button onClick={reset}>再测一次</Button>
            ) : null}
          </Space>
          {error ? <Alert type="error" showIcon message={error} style={{ marginTop: 8 }} /> : null}
          {submitError ? <Alert type="error" showIcon message={submitError} style={{ marginTop: 8 }} /> : null}
        </Form>
      </ProCard>

      {/* 运行中 / 排队 → 进度 */}
      {task && !terminal ? <DataTaskProgressPanel task={task} /> : null}

      {/* 完成 → 结果；失败/取消 → 说明 */}
      {task && terminal ? (
        report ? (
          <Space id={ANCHOR} direction="vertical" style={{ width: '100%' }} size={16}>
            <ProCard title="评测结果" bordered>
              <MetricCards metrics={metrics} />
              <div style={{ marginTop: 4 }}>
                {m?.drift_level ? (
                  <Tag color={levelColor(m.drift_level)} style={{ fontSize: 13, padding: '2px 12px' }}>
                    判定：{m.drift_level}
                  </Tag>
                ) : null}
                <Tag color="default">有效样本 基准 {m?.ref_sample_count ?? '—'} / 待测 {m?.target_sample_count ?? '—'}</Tag>
                <Tag color="default">置换次数 n_perm = {m?.n_perm ?? '—'}</Tag>
                <Tag color="default">分块大小 = {m?.batch_size ?? '—'}</Tag>
              </div>
              {m?.skipped_reason ? (
                <Alert type="warning" showIcon message={`未执行置换检验：${m.skipped_reason}`} style={{ marginTop: 8 }} />
              ) : null}
            </ProCard>

            {m?.batch_mmd_list && m.batch_mmd_list.length > 0 ? (
              <ProCard title="分块 MMD 扫描（每块 = 待测文本滑动窗口）" bordered size="small">
                <ReactECharts style={{ height: 260 }} option={blockMmdOption(m.batch_mmd_list)} />
              </ProCard>
            ) : null}

            {m?.top_k_drift_texts ? (
              m.top_k_drift_texts.length > 0 ? (
                <ProCard title="高漂移文本（语义偏移根源，Top-K）" bordered size="small">
                  <Space direction="vertical" style={{ width: '100%' }}>
                    {m.top_k_drift_texts.map((txt, i) => (
                      <Paragraph
                        key={i}
                        style={{ marginBottom: 0 }}
                        ellipsis={{ rows: 2, expandable: true, symbol: '展开' }}
                      >
                        <Text strong type="danger">{`${i + 1}. `}</Text>
                        {txt}
                      </Paragraph>
                    ))}
                  </Space>
                </ProCard>
              ) : (
                <ProCard title="高漂移文本" bordered size="small">
                  <Alert
                    type="info"
                    showIcon
                    message="全局判定无显著漂移 → 不输出定位样本（分块 MMD 在同分布下只是噪声，取 Top-K 会误导）"
                  />
                </ProCard>
              )
            ) : null}
          </Space>
        ) : (
          <ProCard id={ANCHOR} title="本次评测" bordered>
            <Alert
              type={task.status === 'failed' ? 'error' : 'warning'}
              showIcon
              message={
                task.status === 'failed'
                  ? `评测失败：${task.error || '未知错误'}`
                  : '任务已取消。'
              }
            />
          </ProCard>
        )
      ) : null}

      {/* 任务历史 */}
      {/* 任务历史（统一：数据族 + 算法族） */}
      <TaskHistoryPanel refreshKey={historyKey} anchorId={ANCHOR} kinds={['text_drift']} />
    </>
  );
}

/* 分块 MMD 折线图（每块一个点） */
function blockMmdOption(list: number[]) {
  return {
    grid: { left: 8, right: 16, top: 32, bottom: 24, containLabel: true },
    tooltip: { trigger: 'axis' },
    xAxis: {
      type: 'category',
      name: '分块序号',
      data: list.map((_, i) => `#${i + 1}`),
    },
    yAxis: { type: 'value', name: 'MMD' },
    series: [
      {
        type: 'line',
        data: list,
        smooth: true,
        symbolSize: 5,
        lineStyle: { width: 2 },
        areaStyle: { opacity: 0.08 },
        itemStyle: { color: '#1890ff' },
      },
    ],
  };
}
