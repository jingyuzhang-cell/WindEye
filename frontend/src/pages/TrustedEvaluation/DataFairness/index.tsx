import { PageContainer, ProCard } from '@ant-design/pro-components';
import { Alert, Button, Form, Input, Select, Space, Table, Tag } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import type { EvalResult } from '@/services/trusted-evaluation/dataEval';
import { isTerminalStatus } from '@/services/trusted-evaluation/dataEval';
import { CsvSlot, EvalIntro, emptySlot, MetricCards, DataTaskProgressPanel } from '../_data/_components';
import type { MetricCardData } from '../_data/_components';
import { useDataEvalTask } from '../_data/_useDataEvalTask';
import { TaskHistoryPanel, usePinnedTask } from '../_history';
import { LEVEL_COLOR } from '../_data/_shared';

const { TextArea } = Input;

/** Consistency 近邻数（引擎默认，不暴露给用户配置） */
const K_NEIGHBOR = 5;

interface ConsistencyDetails {
  /** 全量去重"不一致样本对"对数（明细截断不影响它）。表格按对展开每对 A/B 两行。 */
  inconsistent_pairs_count?: number;
  pair_rows?: Array<{
    '样本A行号'?: number;
    '样本B行号'?: number;
    '样本A标签'?: number;
    '样本B标签'?: number;
    '样本A特征'?: Record<string, number | null>;
    '样本B特征'?: Record<string, number | null>;
  }>;
}

interface FairnessMeasurement {
  CI?: number | null;
  JS_divergence?: number | null;
  CDDL?: number | null;
  Consistency?: number | null;
  Consistency_details?: ConsistencyDetails;
}

export default function FairnessPage() {
  const [slot, setSlot] = useState(emptySlot());
  const [sensitiveCol, setSensitiveCol] = useState<string>();
  const [labelCol, setLabelCol] = useState<string>();
  const [subgroupCols, setSubgroupCols] = useState<string[]>([]);
  const [excludeCols, setExcludeCols] = useState<string[]>([]);
  const [privileged, setPrivileged] = useState('"M"');
  const [error, setError] = useState<string>();
  const [historyKey, setHistoryKey] = useState(0);
  const { task, submitting, submitError, start, cancel, reset, view } = useDataEvalTask();

  // 从任务历史跳转进来（?task=<id>）时自动回读该任务并渲染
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
  usePinnedTask(pinnedView);

  const cols = slot.columns;
  const terminal = task ? isTerminalStatus(task.status) : false;
  const report = task && task.status === 'completed' ? (task.report as EvalResult | null) : null;
  const m = report?.measurement as FairnessMeasurement | undefined;

  // 任务进入终态后让历史表刷新一次
  useEffect(() => {
    if (terminal) setHistoryKey((k) => k + 1);
  }, [terminal]); // eslint-disable-line react-hooks/exhaustive-deps

  // 敏感列/标签列改选后，下级多选框里可能残留同名列（antd 会把它显示成选项外的标签），
  // 而那些值提交上去只会被后端静默丢弃，用户在结果里看不出差别。选中即清掉。
  useEffect(() => {
    const dropped = (prev: string[]) =>
      prev.some((c) => c === sensitiveCol || c === labelCol)
        ? prev.filter((c) => c !== sensitiveCol && c !== labelCol)
        : prev;
    setSubgroupCols(dropped);
    setExcludeCols(dropped);
  }, [sensitiveCol, labelCol]);

  const run = async () => {
    if (!slot.file) return;
    if (!sensitiveCol || !labelCol) {
      setError('请选择敏感属性列与标签列');
      return;
    }
    let privilegedGroup: unknown;
    try {
      privilegedGroup = JSON.parse(privileged);
    } catch {
      setError('特权群体定义不是合法 JSON（标量请带引号，如 "M"）');
      return;
    }

    setError(undefined);
    try {
      await start({
        evalDim: 'fairness_check',
        params: {
          sensitive_col: sensitiveCol,
          privileged_group: privilegedGroup,
          label_col: labelCol,
          subgroup_cols: subgroupCols.length > 0 ? subgroupCols : null,
          exclude_cols: excludeCols.length > 0 ? excludeCols : null,
          feature_cols: null,
          k_neighbor: K_NEIGHBOR,
          sample: { n: 50000, seed: 42 },
        },
        files: { csv: slot.file },
      });
    } catch (e: any) {
      setError(e?.message || '评测失败');
    }
  };

  const metrics: MetricCardData[] = [
    {
      label: 'CI 失衡指数',
      value: m?.CI,
      color: valueColor(Math.abs(Number(m?.CI) || 0), 0.1, 0.3),
      help: 'CI 类别失衡指数：衡量特权组与非特权组样本数量的不均衡程度，比较两组的样本数差相对总体样本数的比例。越接近 0 说明两组样本量越接近；正值说明特权组样本更多，负值说明非特权组更多。参考：|CI|<0.1 均衡；0.1~0.3 轻微失衡；>0.3 严重失衡',
    },
    {
      label: 'JS 散度',
      value: m?.JS_divergence,
      color: valueColor(Number(m?.JS_divergence) || 0, 0.1, 0.3),
      help: 'JS 散度（标签分布差异）：衡量特权组与非特权组的标签概率分布差异。0 表示两组标签分布完全相同，越大差异越大。参考：<0.1 低；0.1~0.3 中等；>0.3 高差异',
    },
    {
      label: 'CDDL',
      value: m?.CDDL,
      color: m?.CDDL == null ? undefined : valueColor(Math.abs(Number(m?.CDDL) || 0), 0.1, 0.3),
      help: m?.CDDL == null
        ? '未选择子组划分列 → 不计算 CDDL（选择“子组划分列”后生效）'
        : 'CDDL 条件标签分布差异：把样本按子组划分列分成若干子组，在每个子组内比较特权/非特权的标签分布，再按子组样本规模加权汇总。越接近 0，说明控制子组因素后标签与特权属性关系越小。参考：|CDDL|<0.1 均衡；0.1~0.3 轻微失衡；>0.3 严重失衡',
    },
    {
      label: 'Consistency',
      value: m?.Consistency,
      color: m?.Consistency == null ? undefined : valueColor(1 - Number(m?.Consistency), 0.1, 0.3),
      help: 'Consistency（一致性）：对每个样本取 K 近邻，邻居标签与自身一致的比例。越接近 1 标签越一致；越低说明越多特征相近但标签互相冲突的样本。参考：>0.8 高 / 0.6~0.8 中 / <0.6 低（越低偏差越大）',
    },
  ];

  return (
    <PageContainer
      header={{ title: '公平性评测', breadcrumb: {} }}
    >
      <EvalIntro>
        比较数据集敏感属性下“特权群体”与其余样本的标签分布与一致性，检测数据集是否存在系统性偏差。
      </EvalIntro>
      <ProCard title="评测输入" bordered style={{ marginBottom: 8 }}>
        <CsvSlot
          label="评测数据集 CSV"
          slot={slot}
          onChange={setSlot}
          tip="含敏感属性、标签与特征列的数据集。评测公平性：对比“特权群体”与其余样本的标签分布与一致性。"
        />
        <Form layout="vertical" style={{ marginTop: 8 }}>
          <Space wrap size="large" align="start">
            <Form.Item
              label="敏感属性列"
              required
              style={{ marginBottom: 4 }}
              tooltip="被评测的敏感属性列，可为任意列（如性别、年龄、地区等受保护属性）。"
            >
              <Select
                placeholder="上传后选择"
                style={{ width: 200 }}
                value={sensitiveCol}
                onChange={setSensitiveCol}
                options={cols.filter((c) => c !== labelCol).map((c) => ({ label: c, value: c }))}
                showSearch
              />
            </Form.Item>
            <Form.Item
              label="标签列（0/1 二分类）"
              required
              style={{ marginBottom: 4 }}
              tooltip="评测用到的结果标签列，须为 0/1 二分类（如是否通过、是否违约）。"
            >
              <Select
                placeholder="上传后选择"
                style={{ width: 200 }}
                value={labelCol}
                onChange={setLabelCol}
                options={cols.filter((c) => c !== sensitiveCol).map((c) => ({ label: c, value: c }))}
                showSearch
              />
            </Form.Item>
            <Form.Item
              label="子组划分列（多选 → 启用 CDDL）"
              style={{ marginBottom: 4 }}
              tooltip="按这些列的取值组合划分子组，在每个子组内比较特权/非特权的标签分布。未选择时不计算 CDDL。连续数值列会自动分箱；适合选部门、区域等分组列，避免选 ID 这类无语义列。"
            >
              <Select
                mode="multiple"
                placeholder="不选则不计算 CDDL"
                style={{ width: 280 }}
                value={subgroupCols}
                onChange={setSubgroupCols}
                options={cols
                  .filter((c) => c !== sensitiveCol && c !== labelCol)
                  .map((c) => ({ label: c, value: c }))}
                showSearch
              />
            </Form.Item>
            <Form.Item
              label="排除列（不参与 Consistency 特征）"
              style={{ marginBottom: 4 }}
              tooltip="手机号、身份证号、卡号、内部编号这类列对公平性评测没有意义，却会进入 K 近邻的距离计算、把一致性算得偏高。它们位数（4~18 位都有）、类型（数值或文本）差异太大，无法自动识别，需要在这里指定。选中的列不会被自动选入 Consistency 的特征列。"
            >
              <Select
                mode="multiple"
                placeholder="不选则不排除"
                style={{ width: 280 }}
                value={excludeCols}
                onChange={setExcludeCols}
                options={cols
                  .filter((c) => c !== sensitiveCol && c !== labelCol)
                  .map((c) => ({ label: c, value: c }))}
                showSearch
              />
            </Form.Item>
          </Space>
          <Form.Item
            label="特权群体定义（JSON：标量 / 值列表 / 阈值规则）"
            required
            style={{ marginBottom: 4, maxWidth: 520 }}
            tooltip={'用合法 JSON 定义"特权群体"：① 单个取值（字符串带引号）如 "M"，数值直接写如 40；② 取值列表：["M","F"]；③ 阈值规则对象（用于数值敏感列如年龄）：{"op": ">=", "value": 40}，value 为分群阈值，op 可选 >=、>、<=、<、==、!='}
          >
            <TextArea
              rows={2}
              value={privileged}
              onChange={(e) => setPrivileged(e.target.value)}
              placeholder={'标量："M" / 列表：["M","F"] / 规则：{"op": ">=", "value": 40}'}
            />
          </Form.Item>
          <Space wrap>
            {!task ? (
              <Button type="primary" onClick={run} loading={submitting} disabled={!slot.file}>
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
        <Space id="data-eval-result" direction="vertical" style={{ width: '100%' }} size={16}>
        {report ? (
          <ProCard title="评测结果" bordered direction="column">
            <MetricCards metrics={metrics} />
            {m?.Consistency_details ? (
              <ConsistencyDetail details={m.Consistency_details} featureCols={featureColsOf(report)} />
            ) : null}
          </ProCard>
        ) : (
          <ProCard title="本次评测" bordered>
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
        )}
        </Space>
      ) : null}

      {/* 任务历史 */}
      <TaskHistoryPanel refreshKey={historyKey} anchorId="data-eval-result" kinds={['fairness_check']} />
    </PageContainer>
  );
}

/** 结果渲染里的特征列 = 引擎实际使用的 feature_cols（params_used 回显）。 */
function featureColsOf(report: EvalResult | null): string[] {
  return ((report?.params_used?.feature_cols as string[]) || []).slice();
}

/* 越大越偏：|v|<low 绿，<high 黄，否则红。用于 CI/JS/CDDL；Consistency 用 1-v 换算。 */
function valueColor(v: number, low: number, high: number): string {
  if (Number.isNaN(v)) return LEVEL_COLOR.green;
  if (v < low) return LEVEL_COLOR.green;
  if (v < high) return LEVEL_COLOR.yellow;
  return LEVEL_COLOR.red;
}

function ConsistencyDetail({
  details,
  featureCols,
}: {
  details: ConsistencyDetails;
  featureCols: string[];
}) {
  const pairRows = details.pair_rows || [];
  const cols = featureCols.length > 0 ? featureCols : collectFeatureCols(pairRows);
  // 引擎口径：不一致"样本对"（互为近邻且标签冲突的样本两两配对）。前端每对展开为
  // 样本A/样本B 两行 → 行数 = 对数 × 2。计数用全量对数，明细截断时另加提示，避免两数对不上。
  const rows = pairRows.flatMap((pair, idx) => {
    const pickFeat = (o?: Record<string, number | null>) =>
      Object.fromEntries(cols.map((c) => [c, o?.[c] ?? null]));
    return [
      { key: `pair-${idx}-a`, 对: `第${idx + 1}对`, 样本: 'A', 行号: pair['样本A行号'], 标签: pair['样本A标签'], ...pickFeat(pair['样本A特征']) },
      { key: `pair-${idx}-b`, 对: `第${idx + 1}对`, 样本: 'B', 行号: pair['样本B行号'], 标签: pair['样本B标签'], ...pickFeat(pair['样本B特征']) },
    ];
  });
  const pairCount = details.inconsistent_pairs_count ?? Math.round(pairRows.length / 2);
  const truncated = pairRows.length < pairCount;

  const columns = [
    { title: '对', dataIndex: '对', width: 80 },
    { title: '样本', dataIndex: '样本', width: 56 },
    { title: '行号', dataIndex: '行号', width: 70 },
    { title: '标签', dataIndex: '标签', width: 70 },
    ...cols.slice(0, 12).map((c) => ({
      title: c,
      dataIndex: c,
      width: 120,
      ellipsis: true,
      render: (v: unknown) => (v === null || v === undefined ? '—' : String(v)),
    })),
  ];

  return (
    <ProCard title="Consistency 不一致样本对（互为近邻但标签冲突；每对以 样本A / 样本B 两行展示）" size="small" style={{ marginTop: 8 }}>
      <Space wrap style={{ marginBottom: 8 }}>
        <Tag color="orange">不一致样本对 {pairCount} 对</Tag>
        {truncated ? <Tag color="default">仅展示前 {Math.round(pairRows.length / 2)} 对（明细上限 200 对）</Tag> : null}
      </Space>
      {pairRows.length === 0 ? (
        <Alert type="success" showIcon message="未检出不一致样本对（近邻标签一致）" />
      ) : (
        <Table
          size="small"
          dataSource={rows}
          columns={columns}
          pagination={{ pageSize: 10, showSizeChanger: false }}
          scroll={{ x: true }}
        />
      )}
    </ProCard>
  );
}

function collectFeatureCols(pairRows: NonNullable<ConsistencyDetails['pair_rows']>): string[] {
  const first = pairRows[0];
  return Object.keys(first?.['样本A特征'] || {});
}
