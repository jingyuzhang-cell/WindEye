/**
 * 算法评测页共用外壳：封装「待测模型端点 + 各类型参数表单 → 提交 → 轮询 →
 * 进度 → 结果报告 + 任务历史」的公共骨架。各评测类型页只填各自的表单控件与
 * 结果渲染（通过 renderForm / renderReport 注入）。
 *
 * 数据源：/dims（各类型说明）+ /datasets（服务端预置题集）。
 */
import { PageContainer, ProCard } from '@ant-design/pro-components';
import { Alert, Button, Form, Space } from 'antd';
import React, { useEffect, useMemo, useState } from 'react';
import type {
  DatasetInfo,
  EvalTypeMeta,
  LLMEvalType,
  LLMTaskDetail,
  LLMTaskSummary,
  TargetModelParams,
} from '@/services/trusted-evaluation/llmEval';
import {
  getLLMTask,
  getLLMTaskDetailReport,
  isTerminalStatus,
  listLLMDatasets,
  listLLMDims,
  listLLMTasks,
} from '@/services/trusted-evaluation/llmEval';
import type { ExportFormat } from '../_export';
import { runExport } from '../_export';
import type { ModelEndpointPresets, ModelEndpointValue } from './_components';
import {
  ENDPOINT_DEFAULT,
  ModelEndpointInput,
  TaskHistoryTable,
  TaskProgressPanel,
} from './_components';
import { fmtTime, statusMeta } from './_shared';
import { useEvalTask } from './_useEvalTask';

/** renderForm 上下文：端点与类型参数的状态 + 读写方法 */
export interface EvalFormCtx {
  endpoint: ModelEndpointValue;
  setEndpoint: (patch: Partial<ModelEndpointValue>) => void;
  params: Record<string, unknown>;
  setParam: (key: string, value: unknown) => void;
  dataset?: DatasetInfo;
  dim?: EvalTypeMeta;
  refreshMetadata: () => Promise<void>;
}

interface EndpointHistoryEntry {
  base_url: string;
  model: string;
}

const ENDPOINT_HISTORY_LIMIT = 20;

function endpointHistoryKey(evalType: LLMEvalType): string {
  return `trusted-evaluation:${evalType}:endpoint-history-v1`;
}

function exactOptions(values: Array<string | undefined>) {
  return Array.from(
    new Set(values.map((value) => value?.trim()).filter(Boolean) as string[]),
  ).map((value) => ({ value, label: value }));
}

export interface EvalLLMPageProps {
  evalType: LLMEvalType;
  /** 页面标题（菜单名） */
  pageTitle: string;
  /** 顶部评测简介（说明评测对象/数据题集/输出） */
  intro?: React.ReactNode;
  /** 是否展示服务端提供的评测类型简介。 */
  showDescription?: boolean;
  /** 类型参数初始默认值（如 { sample_count: 20 }；与 eval_proj 引擎 evaluation.yaml 默认一致） */
  defaultParams?: Record<string, unknown>;
  /** 当前模块的端点默认值；未提供时使用公共本地端点占位值。 */
  defaultEndpoint?: ModelEndpointValue;
  /** 接口地址和模型名的可选预设；控件仍允许直接输入自定义值。 */
  endpointPresets?: ModelEndpointPresets;
  /** 表单控件（置于「待测模型端点」卡下方） */
  renderForm: (ctx: EvalFormCtx) => React.ReactNode;
  /** 完成后渲染该类型的 compact 报告对象 */
  renderReport: (report: Record<string, any>) => React.ReactNode;
  /** 除模型端点外还需满足的必选条件（如 performance 需选科目）；缺省=仅需端点 */
  extraRequired?: (ctx: EvalFormCtx) => boolean;
  /** 未满足 extraRequired 时的提示文案 */
  extraRequiredHint?: string;
}

export function EvalLLMPage({
  evalType,
  pageTitle,
  intro,
  showDescription = true,
  defaultParams,
  defaultEndpoint,
  endpointPresets,
  renderForm,
  renderReport,
  extraRequired,
  extraRequiredHint,
}: EvalLLMPageProps) {
  const [endpoint, setEndpointState] = useState<ModelEndpointValue>({
    ...ENDPOINT_DEFAULT,
    ...(defaultEndpoint || {}),
  });
  const [params, setParams] = useState<Record<string, unknown>>({
    ...(defaultParams || {}),
  });
  const [dims, setDims] = useState<Record<string, EvalTypeMeta>>({});
  const [datasets, setDatasets] = useState<DatasetInfo[]>([]);
  const [history, setHistory] = useState<LLMTaskSummary[]>([]);
  const [endpointHistory, setEndpointHistory] = useState<
    EndpointHistoryEntry[]
  >([]);
  const [viewError, setViewError] = useState<string>();

  const { task, submitting, submitError, start, cancel, reset, view } =
    useEvalTask();

  const setEndpoint = (patch: Partial<ModelEndpointValue>) =>
    setEndpointState((prev) => ({ ...prev, ...patch }));
  const setParam = (key: string, value: unknown) =>
    setParams((prev) => ({ ...prev, [key]: value }));

  const loadMeta = async () => {
    try {
      const [d, ds] = await Promise.all([listLLMDims(), listLLMDatasets()]);
      setDims(d || {});
      setDatasets(ds || []);
    } catch {
      // 元数据拉取失败不阻塞页面
    }
  };
  const loadHistory = async () => {
    try {
      setHistory(await listLLMTasks(30, evalType));
    } catch {
      // 历史拉取失败不阻塞页面
    }
  };

  useEffect(() => {
    loadMeta();
    loadHistory();
    try {
      const raw = window.localStorage.getItem(endpointHistoryKey(evalType));
      const parsed = raw ? JSON.parse(raw) : [];
      if (Array.isArray(parsed)) {
        setEndpointHistory(
          parsed
            .filter(
              (item) =>
                item &&
                typeof item.base_url === 'string' &&
                typeof item.model === 'string',
            )
            .slice(0, ENDPOINT_HISTORY_LIMIT),
        );
      }
    } catch {
      // localStorage 不可用或历史格式损坏时忽略，不阻塞评测。
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const dim = dims[evalType];
  const dataset = useMemo(
    () => datasets.find((d) => d.eval_type === evalType),
    [datasets, evalType],
  );
  const mergedEndpointPresets = useMemo<ModelEndpointPresets>(
    () => ({
      baseUrls: exactOptions([
        ...(endpointPresets?.baseUrls || []).map((item) => item.value),
        ...endpointHistory.map((item) => item.base_url),
      ]),
      models: exactOptions([
        ...(endpointPresets?.models || []).map((item) => item.value),
        ...endpointHistory.map((item) => item.model),
      ]),
    }),
    [endpointHistory, endpointPresets],
  );

  const rememberEndpoint = () => {
    const base_url = endpoint.base_url?.trim();
    const model = endpoint.model?.trim();
    if (!base_url || !model) return;
    const next = [
      { base_url, model },
      ...endpointHistory.filter(
        (item) => item.base_url !== base_url || item.model !== model,
      ),
    ].slice(0, ENDPOINT_HISTORY_LIMIT);
    setEndpointHistory(next);
    try {
      window.localStorage.setItem(
        endpointHistoryKey(evalType),
        JSON.stringify(next),
      );
    } catch {
      // 浏览器禁用持久化时仍保留当前页面内的历史。
    }
  };

  const clearEndpointHistory = () => {
    setEndpointHistory([]);
    try {
      window.localStorage.removeItem(endpointHistoryKey(evalType));
    } catch {
      // 浏览器禁用持久化时清理当前页面状态即可。
    }
  };

  const terminal = task ? isTerminalStatus(task.status) : false;
  // 任务进入终态后刷新一次历史
  useEffect(() => {
    if (terminal) loadHistory();
  }, [terminal]); // eslint-disable-line react-hooks/exhaustive-deps

  // 校验可提交（模型端点必填；类型页可追加必选条件）
  const ctx: EvalFormCtx = {
    endpoint,
    setEndpoint,
    params,
    setParam,
    dataset,
    dim,
    refreshMetadata: loadMeta,
  };
  const endpointOk = !!endpoint.base_url?.trim() && !!endpoint.model?.trim();
  const extraOk = extraRequired ? extraRequired(ctx) : true;
  const readyOk = endpointOk && extraOk;
  const report = getCompactReport(task);

  const submit = async () => {
    const typeParams: Record<string, unknown> = { ...params };
    const targetModel: TargetModelParams = {
      base_url: endpoint.base_url?.trim(),
      model: endpoint.model?.trim(),
      api_key: endpoint.api_key?.trim() ? endpoint.api_key.trim() : undefined,
    };
    try {
      await start({
        evalType,
        params: { target_model: targetModel, [evalType]: typeParams },
      });
      rememberEndpoint();
    } catch {
      // start 内部已 setSubmitError
    }
  };

  // 历史表「查看结果」：拉取同类型终态任务详情（含 report）复用结果区渲染
  const handleView = async (t: LLMTaskSummary) => {
    if (t.eval_type !== evalType) return; // 历史混排，只回看本页类型（按钮也已按类型隐藏）
    try {
      setViewError(undefined);
      await view(t.task_id);
    } catch (e: any) {
      setViewError(e?.message || '拉取任务结果失败');
    }
  };

  // 历史表「导出」：详情里的 report 是「evaluations[类型].report」结构，
  // 摘要得按任务自己的类型取，不能用当前页面的 evalType
  const handleExport = async (t: LLMTaskSummary, format: ExportFormat) => {
    try {
      const detail = await getLLMTask(t.task_id);
      const compact = getCompactReport({
        ...detail,
        eval_type: t.eval_type,
      } as LLMTaskDetail);
      // 合并报告是裁过的摘要，逐题记录只落在报告目录的明细文件里；
      // CSV 不带明细（量可能上万行），故只给 JSON 回读。取不到就留空。
      let full: unknown;
      if (format === 'json') {
        full = await getLLMTaskDetailReport(t.task_id).catch(() => undefined);
      }
      runExport(
        {
          kind: t.eval_type,
          meta: {
            task_id: detail.task_id,
            eval_type: detail.eval_type,
            状态: statusMeta(detail.status).label,
            提交时间: fmtTime(detail.created_at),
            开始时间: fmtTime(detail.started_at),
            结束时间: fmtTime(detail.finished_at),
            ...(detail.params || {}),
          },
          payload: compact,
          raw: detail.report,
          detail: full,
        },
        format,
      );
    } catch (e: any) {
      setViewError(`导出失败：${e?.message || '任务已不在内存中'}`);
    }
  };

  return (
    <PageContainer header={{ title: pageTitle, breadcrumb: {} }}>
      {/* 评测说明（仅方法简介，不含数据题集/科目等展示性信息） */}
      {showDescription && dim?.description ? (
        <ProCard size="small" bordered style={{ marginBottom: 8 }}>
          <Alert type="info" showIcon message={dim.description} />
        </ProCard>
      ) : null}

      {/* 提交区 */}
      <ProCard title="评测输入" bordered style={{ marginBottom: 8 }}>
        <ModelEndpointInput
          value={endpoint}
          onChange={setEndpoint}
          disabled={submitting || (!!task && !terminal)}
          presets={mergedEndpointPresets}
          onRemember={rememberEndpoint}
          onClearHistory={clearEndpointHistory}
          rememberedCount={endpointHistory.length}
        />
        {intro}
        <Form layout="vertical" style={{ marginTop: 8 }}>
          {renderForm(ctx)}

          {!readyOk ? (
            <Alert
              type="error"
              showIcon
              style={{ marginBlockEnd: 8 }}
              message={
                !endpointOk
                  ? '请先填写待测模型的接口地址与模型名'
                  : extraRequiredHint || '还有必选项未填'
              }
            />
          ) : null}

          <Space wrap>
            {!task ? (
              <Button
                type="primary"
                onClick={submit}
                loading={submitting}
                disabled={!readyOk}
              >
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
          {submitError ? (
            <Alert
              type="error"
              showIcon
              message={submitError}
              style={{ marginTop: 8 }}
            />
          ) : null}
        </Form>
      </ProCard>

      {/* 运行中 / 排队 → 进度 */}
      {task && !terminal ? <TaskProgressPanel task={task} /> : null}

      {/* 完成 / 失败 / 取消 → 终态说明 */}
      {task && terminal ? (
        <ProCard
          id="eval-result"
          title="本次评测"
          bordered
          style={{ marginBottom: 8 }}
        >
          {task.status === 'completed' && report ? (
            renderReport(report)
          ) : task.status === 'completed' && !report ? (
            <Alert
              type="warning"
              showIcon
              message="任务已完成，但报告结构为空/未知，无法渲染。详见后端 eval_llm/reports/runs/ 目录。"
            />
          ) : (
            <Alert
              type={task.status === 'failed' ? 'error' : 'warning'}
              showIcon
              message={
                task.status === 'failed'
                  ? `评测失败：${task.error || '未知错误'}`
                  : `任务已取消。部分已完成样本保留在后端报告目录（reports/runs/${task.task_id}/）。`
              }
            />
          )}
        </ProCard>
      ) : null}

      {/* 任务历史 */}
      <ProCard title="当前页面评测历史" size="small" bordered>
        {viewError ? (
          <Alert
            type="error"
            showIcon
            message={viewError}
            style={{ marginBottom: 8 }}
          />
        ) : null}
        {history.length === 0 ? (
          <Alert
            type="info"
            showIcon
            message="还没有任务记录。提交上面的评测后会自动出现在这里。"
          />
        ) : (
          <TaskHistoryTable
            tasks={history.filter((item) => item.eval_type === evalType)}
            onSelect={handleView}
            matchType={evalType}
            exportTask={handleExport}
          />
        )}
      </ProCard>
    </PageContainer>
  );
}

/** 从任务里取出本类型的 compact 报告对象（evaluations[type].report）。 */
export function getCompactReport(
  task: LLMTaskDetail | null,
): Record<string, any> | null {
  if (!task?.report || task.status !== 'completed') return null;
  const evalStatus = task.report?.evaluations?.[task.eval_type];
  if (evalStatus?.status !== 'completed') return null;
  return (evalStatus.report as Record<string, any>) || null;
}
