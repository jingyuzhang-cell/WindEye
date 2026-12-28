import { ProCard, StatisticCard } from '@ant-design/pro-components';
import { Alert, Button, Form, InputNumber, Select, Space, Table, Tag } from 'antd';
import { useCallback, useEffect, useMemo, useState } from 'react';
import ReactECharts from 'echarts-for-react';
import type { EvalResult } from '@/services/trusted-evaluation/dataEval';
import { isTerminalStatus } from '@/services/trusted-evaluation/dataEval';
import { CsvSlot, EvalIntro, emptySlot, DataTaskProgressPanel } from '../_data/_components';
import { useDataEvalTask } from '../_data/_useDataEvalTask';
import { TaskHistoryPanel, usePinnedTask } from '../_history';
import { LEVEL_COLOR, levelColor, fmt } from '../_data/_shared';

interface PsiInfo {
  psi: number | null;
  level: string;
}
interface ShapRow {
  feature: string;
  mean_abs_shap: number;
  base_median: number;
  target_median: number;
  median_shift: number;
  direction: string;
}
interface C2stInfo {
  auc?: number | null;
  level?: string | null;
  identical?: boolean;
  shap_skipped?: boolean;
}

interface DriftMeasurement {
  univariate_psi: Record<string, PsiInfo>;
  psi_drifted_features: string[];
  multivariate_c2st: C2stInfo | null;
  shap_attribution_topk: ShapRow[] | null;
  feature_cols_used: string[] | null;
  c2st_error: string | null;
}

/** 结果区锚点 id：与文本漂移视图分开，避免两视图常驻挂载时 getElementById 串到对方。 */
const ANCHOR = 'drift-data-result';

/**
 * 数值漂移视图（漂移评测 · 数值页签）。外壳（页面标题/页签）由 ../Drift/index.tsx 提供。
 * `active` = 本页签是否为当前页签（两视图常驻挂载，只有当前页签该响应 ?task= 回看）。
 */
export function DataDriftView({ active = true }: { active?: boolean }) {
  const [baseSlot, setBaseSlot] = useState(emptySlot());
  const [targetSlot, setTargetSlot] = useState(emptySlot());
  const [featureCols, setFeatureCols] = useState<string[]>([]);
  const [excludeCols, setExcludeCols] = useState<string[]>([]);
  const [nBins, setNBins] = useState(10);
  const [fillna, setFillna] = useState<string>('mean');
  const [topK, setTopK] = useState(5);
  const [error, setError] = useState<string>();
  const [historyKey, setHistoryKey] = useState(0);
  const { task, submitting, submitError, start, cancel, reset, view } = useDataEvalTask(ANCHOR);

  const commonCols = useMemo(() => {
    const set = new Set(baseSlot.columns);
    return targetSlot.columns.filter((c) => set.has(c));
  }, [baseSlot.columns, targetSlot.columns]);

  const terminal = task ? isTerminalStatus(task.status) : false;
  const report = task && task.status === 'completed' ? (task.report as EvalResult | null) : null;
  const m = report?.measurement as DriftMeasurement | undefined;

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
    if (!baseSlot.file || !targetSlot.file) {
      setError('请先上传基准与待测两个 CSV');
      return;
    }
    const params: Record<string, unknown> = {
      feature_cols: featureCols.length > 0 ? featureCols : null,
      exclude_cols: excludeCols.length > 0 ? excludeCols : null,
      n_bins: nBins,
      test_size: 0.3,
      random_state: 42,
      fillna_strategy: fillna,
      top_k: topK,
      shap_sample_size: 1000,
    };

    setError(undefined);
    try {
      await start({
        evalDim: 'data_drift',
        params,
        files: { csv_base: baseSlot.file, csv_target: targetSlot.file },
      });
    } catch (e: any) {
      setError(e?.message || '评测失败');
    }
  };

  const c2st = m?.multivariate_c2st;
  const hasDrift = !!c2st && c2st.level !== '无显著漂移';

  // 按列排序好的 PSI 明细（用于表格 + 条形图）
  const psiSorted = useMemo(() => {
    if (!m?.univariate_psi) return [];
    return Object.entries(m.univariate_psi)
      .map(([col, info]) => ({ col, psi: info.psi, level: info.level }))
      .sort((a, b) => (b.psi ?? -1) - (a.psi ?? -1));
  }, [m?.univariate_psi]);

  const psiTop = psiSorted
    .filter((r): r is { col: string; psi: number; level: string } => r.psi != null)
    .slice(0, 15);

  const metrics = [
    {
      label: 'C2ST AUC（多变量）',
      value: c2st?.auc,
      color: c2st?.level ? levelColor(c2st.level) : undefined,
      help: '方向无关 AUC = 0.5+|AUC−0.5|。>0.6 可区分（轻微）→ 存在漂移；>0.7 显著',
    },
    {
      label: 'PSI 漂移特征数',
      value: m ? (m.psi_drifted_features?.length ?? 0) : undefined,
      color: undefined,
      help: '单变量 PSI ≥ 0.1 的特征数（无显著 0~0.1 / 轻微 0.1~0.2 / 显著 ≥0.2）',
    },
    {
      label: '参与 C2ST 特征数',
      value: m?.feature_cols_used?.length,
      color: undefined,
      help: '双方共有的数值列数量（含缺失处理），由自动选取或您指定',
    },
  ];

  return (
    <>
      <EvalIntro>
        比较基准与待测两批数据的分布差异（仅使用数值列）。
      </EvalIntro>
      <ProCard title="评测输入" bordered style={{ marginBottom: 8 }}>
        <Space direction="vertical" style={{ width: '100%' }} size={0}>
          <CsvSlot
            label="基准数据集 CSV（历史/参考分布）"
            slot={baseSlot}
            onChange={setBaseSlot}
            tip="基准数据集作为对照的参考分布，通常是模型训练或历史时期的数据。"
          />
          <CsvSlot
            label="待测数据集 CSV（当前分布）"
            slot={targetSlot}
            onChange={setTargetSlot}
            tip="待测数据集为要评估其相对基准是否发生漂移的数据（当前/新数据）。"
          />
        </Space>

        <Form layout="vertical" style={{ marginTop: 8 }}>
          <Space wrap size="large" align="start">
            <Form.Item
              label="特征列（不选 = 自动取共有数值列）"
              style={{ marginBottom: 4 }}
              tooltip="参与漂移评测的特征列；不选则自动取两表共有的数值列。两侧列名不一致时仅对齐共有列。"
            >
              <Select
                mode="multiple"
                placeholder="留空自动选取"
                style={{ width: 320 }}
                value={featureCols}
                onChange={setFeatureCols}
                options={commonCols.map((c) => ({ label: c, value: c }))}
                showSearch
                disabled={commonCols.length === 0}
              />
            </Form.Item>
            <Form.Item
              label="排除列（不参与 PSI / C2ST）"
              style={{ marginBottom: 4 }}
              tooltip="手机号、身份证号、卡号、内部编号这类列对分布评测没有意义，还会稀释真实漂移信号。它们位数（4~18 位都有）、类型（数值或文本）差异太大，无法自动识别，需要在这里指定。选中的列会同时从单变量 PSI 与多变量 C2ST 中剔除；若某列同时出现在上方「特征列」，以排除为准。"
            >
              <Select
                mode="multiple"
                placeholder="留空不排除"
                style={{ width: 320 }}
                value={excludeCols}
                onChange={setExcludeCols}
                options={commonCols.map((c) => ({ label: c, value: c }))}
                showSearch
                disabled={commonCols.length === 0}
              />
            </Form.Item>
            <Form.Item
              label="PSI 分箱数"
              style={{ marginBottom: 4 }}
              tooltip="计算单列 PSI 时把数值特征切成多少份区间再比较分布。分箱越多越敏感，但样本不足时每箱人数过少反而抖动；通常 10 较稳。"
            >
              <InputNumber min={2} max={50} value={nBins} onChange={(v) => setNBins(Number(v) || 10)} />
            </Form.Item>
            <Form.Item
              label="C2ST 缺失值策略"
              style={{ marginBottom: 4 }}
              tooltip="C2ST 训练时如何填充两个数据集里的缺失值：mean/median 用该列均值/中位数、mode 用众数、zero 填 0、drop 丢弃含缺失的行。（单变量 PSI 不受影响，它把缺失单独分箱。）"
            >
              <Select
                style={{ width: 140 }}
                value={fillna}
                onChange={setFillna}
                options={['mean', 'median', 'mode', 'zero', 'drop'].map((v) => ({ label: v, value: v }))}
              />
            </Form.Item>
            <Form.Item
              label="SHAP Top-K"
              style={{ marginBottom: 4 }}
              tooltip="SHAP 漂移归因要展示的特征个数：按平均绝对贡献取前 K 个特征。越大看到的特征越多，但靠后的特征贡献通常越小、越接近噪声。"
            >
              <InputNumber min={1} max={50} value={topK} onChange={(v) => setTopK(Number(v) || 5)} />
            </Form.Item>
          </Space>
          <Space wrap>
            {!task ? (
              <Button type="primary" onClick={run} loading={submitting} disabled={!baseSlot.file || !targetSlot.file}>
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
              <StatisticCard.Group direction="row">
                {metrics.map((mt) => (
                  <StatisticCard
                    key={mt.label}
                    statistic={{
                      title: mt.label,
                      value: fmt(mt.value, 4),
                      valueStyle: mt.color ? { color: mt.color } : undefined,
                      tip: mt.help,
                    }}
                  />
                ))}
              </StatisticCard.Group>

              {c2st ? (
                <div style={{ marginTop: 12 }}>
                  <Tag color={levelColor(c2st.level)}>C2ST 判定：{c2st.level}</Tag>
                  {c2st.identical ? <Tag color="blue">两侧文件/特征完全相同</Tag> : null}
                  {!hasDrift && c2st.shap_skipped ? (
                    <Tag color="default">无漂移 → 跳过 SHAP 归因</Tag>
                  ) : null}
                </div>
              ) : null}
              {m?.c2st_error ? <Alert type="warning" showIcon message={`C2ST 降级（仅单变量 PSI）：${m.c2st_error}`} style={{ marginTop: 8 }} /> : null}
            </ProCard>

            {psiTop.length > 0 ? (
              <ProCard title="单变量 PSI Top（漂移贡献）" bordered size="small">
                <ReactECharts style={{ height: Math.min(420, 60 + psiTop.length * 26) }} option={psiBarOption(psiTop)} />
              </ProCard>
            ) : null}

            <ProCard title="逐列 PSI 明细" bordered size="small">
              <Table
                size="small"
                rowKey="col"
                dataSource={psiSorted}
                pagination={{ pageSize: 15, showSizeChanger: false }}
                columns={[
                  { title: '特征列', dataIndex: 'col', ellipsis: true },
                  {
                    title: 'PSI',
                    dataIndex: 'psi',
                    width: 120,
                    render: (v: number | null) => (v == null ? <Tag color="default">—</Tag> : <b>{fmt(v)}</b>),
                  },
                  {
                    title: '漂移等级',
                    dataIndex: 'level',
                    width: 200,
                    render: (lv: string) => <Tag color={levelColor(lv)}>{lv}</Tag>,
                  },
                ]}
              />
            </ProCard>

            {m?.shap_attribution_topk && m.shap_attribution_topk.length > 0 ? (
              <ProCard title="Tree SHAP 漂移归因（Top-K 特征）" bordered size="small">
                <ReactECharts style={{ height: Math.min(420, 80 + m.shap_attribution_topk.length * 30) }} option={shapBarOption(m.shap_attribution_topk)} />
                <Table
                  size="small"
                  rowKey="feature"
                  dataSource={m.shap_attribution_topk}
                  pagination={false}
                  columns={[
                    { title: '特征', dataIndex: 'feature', ellipsis: true },
                    { title: '|SHAP| 贡献', dataIndex: 'mean_abs_shap', width: 120, render: (v: number) => fmt(v, 6) },
                    { title: '基准中位数', dataIndex: 'base_median', width: 120, render: (v: number) => fmt(v) },
                    { title: '待测中位数', dataIndex: 'target_median', width: 120, render: (v: number) => fmt(v) },
                    { title: '中位数偏移', dataIndex: 'median_shift', width: 120, render: (v: number) => fmt(v) },
                    {
                      title: '漂移方向',
                      dataIndex: 'direction',
                      width: 90,
                      render: (d: string) => (
                        <Tag color={d === '升高' ? LEVEL_COLOR.red : d === '降低' ? LEVEL_COLOR.yellow : 'default'}>{d}</Tag>
                      ),
                    },
                  ]}
                />
              </ProCard>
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
      <TaskHistoryPanel refreshKey={historyKey} anchorId={ANCHOR} kinds={['data_drift']} />
    </>
  );
}

/* 逐列 PSI → 横向条形图（按等级着色） */
function psiBarOption(rows: { col: string; psi: number; level: string }[]) {
  const data = rows.slice().reverse(); // echarts 横向条形从下往上画，反转以最大在顶
  return {
    grid: { left: 8, right: 60, top: 8, bottom: 24, containLabel: true },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    xAxis: { type: 'value', name: 'PSI' },
    yAxis: { type: 'category', data: data.map((r) => r.col), axisLabel: { width: 120, overflow: 'truncate' } },
    series: [
      {
        type: 'bar',
        data: data.map((r) => ({
          value: r.psi,
          itemStyle: { color: levelColor(r.level) },
        })),
        barMaxWidth: 18,
      },
    ],
  };
}

/* SHAP 归因 → 横向条形图 */
function shapBarOption(rows: ShapRow[]) {
  const data = rows.slice().reverse();
  return {
    grid: { left: 8, right: 60, top: 8, bottom: 24, containLabel: true },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    xAxis: { type: 'value', name: '平均 |SHAP|' },
    yAxis: { type: 'category', data: data.map((r) => r.feature), axisLabel: { width: 120, overflow: 'truncate' } },
    series: [
      {
        type: 'bar',
        data: data.map((r) => ({ value: r.mean_abs_shap, itemStyle: { color: LEVEL_COLOR.red } })),
        barMaxWidth: 18,
      },
    ],
  };
}
