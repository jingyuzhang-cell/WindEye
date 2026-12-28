import {
  CheckOutlined,
  CloseOutlined,
  InboxOutlined,
  LoadingOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import { PageContainer, ProCard } from '@ant-design/pro-components';
import {
  Alert,
  App,
  Button,
  Checkbox,
  Input,
  Popconfirm,
  Space,
  Tag,
  Typography,
  Upload,
} from 'antd';
import React, { useEffect, useState } from 'react';
import { useSearchParams } from '@umijs/max';
import { fetchAnalysis, subscribeAnalysisRun } from '@/api/governanceRun';
import {
  useGovernanceStepStore,
  type IdentifiedSubject,
  type StepInfo,
  type StepKey,
  type StepStatus,
} from './governanceStepStore';
import {
  CommunityPanel,
  ReportPanel,
  SubgraphPanel,
  TransmissionPanel,
} from './StepPanels';

const { Dragger } = Upload;
const { Text } = Typography;

/** 五步状态机：Step0 风险事件识别 + 四步分析（面板由分步结果直接驱动） */
const STEP_META: { key: StepKey; title: string; description?: string; panel?: 'graph' | 'community' | 'transmission' | 'report' }[] = [
  { key: 'identify', title: '风险事件识别' },
  {
    key: 'subgraph',
    title: '证据子图',
    description:
      '根据风险事件抽取结果，在知识图谱中融合相关实体、事件、关系、法规和时间信息，构建面向该事件的证据子图。',
    panel: 'graph',
  },
  { key: 'community', title: '群体发现', panel: 'community' },
  { key: 'transmission', title: '风险传导', panel: 'transmission' },
  { key: 'report', title: '治理报告', panel: 'report' },
];

const STATUS_META: Record<StepStatus, { color: string; text: string }> = {
  pending: { color: 'default', text: '待执行' },
  running: { color: 'processing', text: '执行中' },
  completed: { color: 'success', text: '已完成' },
  failed: { color: 'error', text: '失败' },
};

/** 完成态细分：命中缓存 / 降级完成 / 正常完成 */
const completedMeta = (info: StepInfo) => {
  if (info.degraded) return { color: 'warning', text: '降级完成' };
  if (info.fromCache) return { color: 'cyan', text: '命中缓存' };
  return STATUS_META.completed;
};

/** 毫秒 → 友好耗时文本（<10s 展示一位小数；≥60s 展示分秒） */
const formatDuration = (ms: number): string => {
  if (!Number.isFinite(ms) || ms < 0) return '';
  if (ms < 10_000) return `${(ms / 1000).toFixed(1)}s`;
  const totalSec = Math.round(ms / 1000);
  if (totalSec < 60) return `${totalSec}s`;
  const min = Math.floor(totalSec / 60);
  const sec = totalSec % 60;
  return `${min}分${sec.toString().padStart(2, '0')}秒`;
};

/**
 * 分析过程时间展示：
 * - running=true 时按 startedAt 实时递增（每秒刷新）；
 * - 结束后展示 durationMs（或 finishedAt-startedAt）；
 * - 无计时数据时渲染 null（兼容旧数据 / 无起始时间的恢复步骤）。
 */
const ElapsedText: React.FC<{
  startedAt?: number | null;
  finishedAt?: number | null;
  durationMs?: number | null;
  running: boolean;
  runningLabel?: string;
  doneLabel?: string;
  style?: React.CSSProperties;
}> = ({
  startedAt,
  finishedAt,
  durationMs,
  running,
  runningLabel = '已用时',
  doneLabel = '耗时',
  style,
}) => {
  const [, tick] = useState(0);
  useEffect(() => {
    if (!running || !startedAt) return;
    const timer = window.setInterval(() => tick((n) => n + 1), 1000);
    return () => window.clearInterval(timer);
  }, [running, startedAt]);

  if (!startedAt) return null;
  const ms = running
    ? Date.now() - startedAt
    : durationMs ?? (finishedAt != null ? finishedAt - startedAt : null);
  if (ms == null) return null;
  return (
    <Text type="secondary" style={{ fontSize: 12, ...style }}>
      {running ? runningLabel : doneLabel} {formatDuration(ms)}
    </Text>
  );
};

/** 步骤节点状态圆标：完成 ✓ / 执行中 loading / 失败 ✕ / 待执行 序号 */
const renderStepIcon = (status: StepStatus, index: number) => {
  const base: React.CSSProperties = {
    width: 24,
    height: 24,
    borderRadius: '50%',
    display: 'inline-flex',
    alignItems: 'center',
    justifyContent: 'center',
    fontSize: 12,
    flex: '0 0 auto',
  };
  if (status === 'completed') {
    return (
      <span style={{ ...base, background: '#1677ff', color: '#fff' }}>
        <CheckOutlined />
      </span>
    );
  }
  if (status === 'running') {
    return (
      <span style={{ ...base, background: '#1677ff', color: '#fff' }}>
        <LoadingOutlined spin />
      </span>
    );
  }
  if (status === 'failed') {
    return (
      <span style={{ ...base, background: '#ff4d4f', color: '#fff' }}>
        <CloseOutlined />
      </span>
    );
  }
  return <span style={{ ...base, border: '1px solid #d9d9d9', color: '#999' }}>{index}</span>;
};

/** 流程图节点：状态圆标 + 标题 + 完成态徽标（命中缓存/降级完成）+ 耗时 */
const StepNode: React.FC<{
  info: StepInfo;
  title: string;
  index: number;
  active: boolean;
  onClick: () => void;
}> = ({ info, title, index, active, onClick }) => {
  const badge =
    info.status === 'completed' && info.fromCache ? (
      <Tag color="cyan" style={{ marginLeft: 6, marginRight: 0 }}>
        命中缓存
      </Tag>
    ) : info.status === 'completed' && info.degraded ? (
      <Tag color="warning" style={{ marginLeft: 6, marginRight: 0 }}>
        降级完成
      </Tag>
    ) : null;
  return (
    <div
      role="button"
      tabIndex={0}
      title="点击查看该步骤面板"
      onClick={onClick}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') onClick();
      }}
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: 8,
        height: 32,
        padding: '0 8px',
        borderRadius: 8,
        cursor: 'pointer',
        whiteSpace: 'nowrap',
        background: active ? 'rgba(22,119,255,0.08)' : undefined,
        boxShadow: active ? 'inset 0 0 0 1px rgba(22,119,255,0.25)' : undefined,
        transition: 'background 0.2s',
      }}
    >
      {renderStepIcon(info.status, index)}
      <span style={{ fontSize: 14 }}>
        {title}
        {badge}
        <ElapsedText
          startedAt={info.startedAt}
          finishedAt={info.finishedAt}
          durationMs={info.durationMs}
          running={info.status === 'running'}
          style={{ marginLeft: 6, fontWeight: 'normal' }}
        />
      </span>
    </div>
  );
};

/** 水平连接线（完成态为蓝色） */
const FlowLine: React.FC<{ done: boolean }> = ({ done }) => (
  <span
    style={{
      flex: 1,
      minWidth: 24,
      height: 2,
      borderRadius: 1,
      background: done ? '#1677ff' : '#e5e5e5',
    }}
  />
);

/**
 * 分叉/汇合连接线：
 * - left：一进两出（竖线位于左侧，横线接入两个并行分支节点）；
 * - right：两进一出（镜像）。
 * 竖线从两个分支节点圆心延伸，高度与两节点堆叠区一致（节点高 32 + 间距 8）。
 */
const BranchLines: React.FC<{ color: string; side: 'left' | 'right' }> = ({ color, side }) => (
  <div style={{ width: 28, minWidth: 28, alignSelf: 'stretch', position: 'relative' }}>
    {side === 'left' ? (
      <>
        {/* 引入线：与上游节点水平对齐（行中心） */}
        <span style={{ position: 'absolute', left: 0, top: 35, width: 10, height: 2, background: color }} />
        <span style={{ position: 'absolute', left: 10, top: 16, bottom: 16, width: 2, background: color }} />
        <span style={{ position: 'absolute', left: 10, top: 15, width: 'calc(100% - 10px)', height: 2, background: color }} />
        <span style={{ position: 'absolute', left: 10, bottom: 15, width: 'calc(100% - 10px)', height: 2, background: color }} />
      </>
    ) : (
      <>
        <span style={{ position: 'absolute', right: 0, top: 35, width: 10, height: 2, background: color }} />
        <span style={{ position: 'absolute', right: 10, top: 16, bottom: 16, width: 2, background: color }} />
        <span style={{ position: 'absolute', right: 10, top: 15, width: 'calc(100% - 10px)', height: 2, background: color }} />
        <span style={{ position: 'absolute', right: 10, bottom: 15, width: 'calc(100% - 10px)', height: 2, background: color }} />
      </>
    )}
  </div>
);

/**
 * 分析流程图：风险事件识别 → 证据子图 →（群体发现 ∥ 风险传导）→ 治理报告。
 * 群体发现与风险传导后端并行执行，此处以分叉/汇合结构并列展示；点击节点跳转对应面板。
 */
const StepFlow: React.FC<{
  steps: Record<StepKey, StepInfo>;
  currentStep: StepKey;
  onSelect: (step: StepKey) => void;
}> = ({ steps, currentStep, onSelect }) => {
  const done = (key: StepKey) => steps[key].status === 'completed';
  const titleOf = (key: StepKey) => STEP_META.find((m) => m.key === key)?.title ?? key;
  const node = (key: StepKey, index: number) => (
    <StepNode
      info={steps[key]}
      title={titleOf(key)}
      index={index}
      active={currentStep === key}
      onClick={() => onSelect(key)}
    />
  );
  const forkColor = done('subgraph') ? '#1677ff' : '#e5e5e5';
  const joinColor = done('community') && done('transmission') ? '#1677ff' : '#e5e5e5';
  return (
    <div style={{ display: 'flex', alignItems: 'center', overflowX: 'auto', padding: '2px 0' }}>
      {node('identify', 1)}
      <FlowLine done={done('identify')} />
      {node('subgraph', 2)}
      <FlowLine done={done('subgraph')} />
      <BranchLines color={forkColor} side="left" />
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        {node('community', 3)}
        {node('transmission', 4)}
      </div>
      <BranchLines color={joinColor} side="right" />
      <FlowLine done={done('community') && done('transmission')} />
      {node('report', 5)}
    </div>
  );
};

/**
 * 2.2 协同监管（分步工作台）
 * - Step0 风险事件上传识别（Dify）→ Step1~4 四步分步分析
 *   · 每步独立执行、手动推进、可重跑、级联失效
 *   · 点击步骤条跳转对应分析面板，识别步骤下不展示面板
 */
const CollaborativeSupervisionPage: React.FC = () => {
  const { message } = App.useApp();
  const [fileList, setFileList] = useState<any[]>([]);
  const [manualName, setManualName] = useState('');
  const [checkedNames, setCheckedNames] = useState<string[]>([]);
  const [searchParams] = useSearchParams();
  const stepStore = useGovernanceStepStore();

  const {
    steps,
    currentStep,
    setCurrentStep,
    identifiedSubjects,
    identifiedEvents,
    kgImportSummary,
    selectedSubjectNames,
    uploading,
    restoredInvalid,
    restoredMessage,
    uploadAndIdentify,
    runStep,
    setSelectedSubjects,
    startAutoRun,
    applyRunEvent,
    analysisId,
    runId,
    runStatus,
    runStartedAt,
    runFinishedAt,
    blacklistInfo,
    taskId,
    taskNo,
    initFromTask,
  } = stepStore;

  // ?taskId=<id> 入口：从监管任务加载主体并绑定分析运行（闭环名单→抽样→任务→协同监管）
  useEffect(() => {
    const rawTaskId = searchParams.get('taskId');
    if (!rawTaskId) return;
    const parsed = Number(rawTaskId);
    if (!Number.isFinite(parsed) || parsed <= 0) return;
    // 仅在首次进入或 taskId 变化时初始化，避免覆盖用户已进行中的操作
    if (taskId !== parsed) {
      initFromTask(parsed);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  const currentStepMeta = STEP_META.find((s) => s.key === currentStep)!;
  const currentStepInfo = steps[currentStep];
  const statusMeta =
    currentStepInfo.status === 'completed'
      ? completedMeta(currentStepInfo)
      : STATUS_META[currentStepInfo.status];

  /** 当前步可执行（Step1-4 需先有主体） */
  const stepRunnable =
    currentStep === 'identify' || (selectedSubjectNames.length > 0 && !uploading);

  /** 一键分析 / 重新分析（force=true 跳过缓存） */
  const handleStartAuto = async (force: boolean) => {
    try {
      await startAutoRun(force);
      message.success(force ? '已启动重新分析' : '已启动一键分析');
    } catch (e) {
      const msg = (e as Error)?.message || '启动失败';
      message.error(msg);
      // 无识别结果时引导用户回识别步（上传文件或手动输入主体）
      if (msg.includes('请先完成风险事件识别')) {
        setCurrentStep('identify');
      }
    }
  };

  // SSE 订阅：runStatus 为 running 时（含刷新后恢复）订阅运行事件流
  useEffect(() => {
    if (runStatus !== 'running' || !runId || !analysisId) return;
    let errorCount = 0;
    const unsubscribe = subscribeAnalysisRun(analysisId, runId, {
      onEvent: (ev) => {
        errorCount = 0;
        applyRunEvent(ev);
      },
      onError: () => {
        // 连接失败（如后端重启）：连续失败后终止重连，并向后端查询权威状态恢复
        errorCount += 1;
        if (errorCount >= 3) {
          unsubscribe();
          useGovernanceStepStore.setState({
            runStatus: 'failed',
            restoredInvalid: true,
            restoredMessage: '分析运行连接中断，正在恢复状态…',
          });
          // GET analysis 恢复：后端已完成的运行会恢复 runStatus=completed
          void useGovernanceStepStore.getState().restoreFromServer();
        }
      },
    });
    return unsubscribe;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runStatus, runId, analysisId]);

  // 轮询兜底：SSE 断流（代理/浏览器节流）时按后端权威状态收敛
  useEffect(() => {
    if (runStatus !== 'running' || !analysisId) return;
    const timer = window.setInterval(async () => {
      const run = await fetchAnalysis(analysisId);
      const serverStatus = run?.status;
      if (serverStatus === 'completed' || serverStatus === 'failed') {
        window.clearInterval(timer);
        await useGovernanceStepStore
          .getState()
          .settleAutoRun(serverStatus === 'completed' ? 'completed' : 'failed');
      }
    }, 5000);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runStatus, analysisId]);

  const handleRunCurrentStep = async () => {
    if (currentStep === 'identify') {
      if (fileList.length === 0) {
        message.warning('请先选择要上传的风险事件文件');
        return;
      }
      const files = fileList.map((f) => f.originFileObj || f).filter(Boolean);
      await uploadAndIdentify(files);
      return;
    }
    await runStep(currentStep);
  };

  const handleSubjectChange = (names: string[]) => {
    setCheckedNames(names);
    const selected = identifiedSubjects.filter((s) => names.includes(s.name));
    setSelectedSubjects(selected);
  };

  // 识别结果变化（识别完成 / 刷新恢复 / 手动指定）时同步勾选框状态，
  // 避免「识别已完成但主体未勾选」导致下游步骤拿不到种子（此前流程跑不通的原因之一）。
  useEffect(() => {
    setCheckedNames(useGovernanceStepStore.getState().selectedSubjectNames);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [identifiedSubjects]);

  /** 手动补充主体：跳过 Step0 直接作为种子 */
  const handleUseManualSubject = () => {
    const name = manualName.trim();
    if (!name) {
      message.warning('请输入主体名称');
      return;
    }
    const subject: IdentifiedSubject = { name, id: '', type: 'COMPANY' };
    setSelectedSubjects([subject]);
    setCheckedNames([name]);
    useGovernanceStepStore.setState({
      identifiedSubjects: [subject],
      identifiedEvents: [],
    });
    useGovernanceStepStore.getState().patchStep('identify', {
      status: 'completed',
      summary: `手动指定主体：${name}`,
    });
    setCurrentStep('subgraph');
  };

  const PANEL_COMPONENTS: Record<string, React.ReactNode> = {
    graph: <SubgraphPanel />,
    community: <CommunityPanel />,
    transmission: <TransmissionPanel />,
    report: <ReportPanel />,
  };

  /** 点击步骤节点跳转：同步切换执行卡与展示面板（识别步骤不展示分析面板） */
  const handleStepChange = (step: StepKey) => {
    setCurrentStep(step);
  };

  const currentPanelKey = currentStepMeta.panel ?? null;

  return (
    <PageContainer title="协同监管">
      <>
        {taskId != null ? (
          <Alert
            type="success"
            showIcon
            style={{ marginBottom: 16 }}
            message={`已从监管任务进入：${taskNo ?? `任务 #${taskId}`}`}
            description="本次协同监管结果将与监管任务绑定，随后可执行合规指标综合评价并回流名单。"
          />
        ) : null}

        {restoredInvalid ? (
          <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 16 }}
            message={restoredMessage}
          />
        ) : null}

          {/* 一键分析操作行 */}
          <ProCard size="small" style={{ marginBottom: 16 }}>
            <Space wrap>
              <Button
                type="primary"
                icon={<ThunderboltOutlined />}
                loading={runStatus === 'running'}
                disabled={runStatus === 'running'}
                onClick={() => handleStartAuto(false)}
              >
                一键分析
              </Button>
              <Popconfirm
                title="将跳过已有计算缓存并重新执行分析，是否继续？"
                okText="重新分析"
                cancelText="取消"
                onConfirm={() => handleStartAuto(true)}
              >
                <Button disabled={runStatus === 'running'}>重新分析</Button>
              </Popconfirm>
              {/* 一键分析总耗时：运行中实时递增，结束后展示本次总耗时 */}
              <ElapsedText
                startedAt={runStartedAt}
                finishedAt={runFinishedAt}
                running={runStatus === 'running'}
                runningLabel="分析已用时"
                doneLabel="本次分析总耗时"
              />
              <Text type="secondary" style={{ fontSize: 12 }}>
                识别完成后点「一键分析」自动执行后续四步；也可点击上方步骤标题，逐步执行与重跑。
              </Text>
            </Space>
          </ProCard>

          {/* 黑名单轻提示（不打断流程；失败时名单已 UPSERT，仍展示结果） */}
          {blacklistInfo && (runStatus === 'completed' || runStatus === 'failed') ? (
            <Alert
              type="info"
              showIcon
              style={{ marginBottom: 16 }}
              message={`监管名单更新：新增 ${blacklistInfo.inserted ?? 0}，更新 ${
                blacklistInfo.updated ?? 0
              }${blacklistInfo.skipped ? `，跳过 ${blacklistInfo.skipped}` : ''}`}
            />
          ) : null}

          {/* 分析流程图：证据子图后「群体发现 ∥ 风险传导」并行执行（点击节点跳转展示） */}
          <ProCard size="small" style={{ marginBottom: 16 }}>
            <StepFlow steps={steps} currentStep={currentStep} onSelect={handleStepChange} />
          </ProCard>

          {/* 当前步执行卡：识别步可上传风险事件文件/手动输入主体；
              其余步可单步执行/重跑（一键分析则自动驱动各步） */}
          <ProCard
            size="small"
            title={currentStepMeta.title}
            extra={
              <Space size={8}>
                <ElapsedText
                  startedAt={currentStepInfo.startedAt}
                  finishedAt={currentStepInfo.finishedAt}
                  durationMs={currentStepInfo.durationMs}
                  running={currentStepInfo.status === 'running'}
                />
                <Tag color={statusMeta.color} style={{ marginRight: 0 }}>
                  {statusMeta.text}
                </Tag>
              </Space>
            }
            style={{ marginBottom: 16 }}
          >
            {currentStep === 'identify' ? (
              <>
                <Dragger
                  multiple
                  accept=".pdf,.docx,.txt"
                  fileList={fileList}
                  beforeUpload={(file) => {
                    setFileList((prev) => [...prev, file]);
                    return false;
                  }}
                  onRemove={(file) => {
                    setFileList((prev) => prev.filter((f) => f.uid !== file.uid));
                  }}
                  style={{ marginBottom: 16 }}
                >
                  <p className="ant-upload-drag-icon">
                    <InboxOutlined />
                  </p>
                  <p className="ant-upload-text">点击或拖拽风险事件文件到此区域</p>
                  <p className="ant-upload-hint">
                    支持 PDF、DOCX、TXT；上传后经风险特征层 Dify 工作流识别相关主体与事件
                  </p>
                </Dragger>
                <Space wrap>
                  <Button
                    type="primary"
                    loading={uploading}
                    onClick={handleRunCurrentStep}
                    disabled={fileList.length === 0}
                  >
                    开始识别
                  </Button>
                  <Input
                    placeholder="或手动输入主体名称（跳过文件识别）"
                    value={manualName}
                    onChange={(e) => setManualName(e.target.value)}
                    style={{ width: 320 }}
                    onPressEnter={handleUseManualSubject}
                  />
                  <Button onClick={handleUseManualSubject}>使用该主体</Button>
                </Space>

                {currentStepInfo.summary ? (
                  <div style={{ marginTop: 16 }}>
                    <Text>{currentStepInfo.summary}</Text>
                    {currentStepInfo.error ? (
                      <div>
                        <Text type="danger">{currentStepInfo.error}</Text>
                      </div>
                    ) : null}
                  </div>
                ) : null}

                {kgImportSummary ? (
                  <div style={{ marginTop: 8 }}>
                    <Text type="secondary">{kgImportSummary}</Text>
                  </div>
                ) : null}

                {identifiedSubjects.length > 0 ? (
                  <div style={{ marginTop: 16 }}>
                    <div style={{ marginBottom: 8 }}>
                      <Text strong>识别主体（勾选参与分析）：</Text>
                    </div>
                    <Checkbox.Group
                      value={checkedNames}
                      onChange={(values) => handleSubjectChange(values as string[])}
                      options={identifiedSubjects.map((s) => ({
                        label: s.id ? `${s.name}（已对齐图谱）` : s.name,
                        value: s.name,
                      }))}
                    />
                  </div>
                ) : null}
                {identifiedEvents.length > 0 ? (
                  <div style={{ marginTop: 8 }}>
                    <Text strong style={{ marginRight: 8 }}>
                      识别事件：
                    </Text>
                    {identifiedEvents.slice(0, 20).map((e) => (
                      <Tag key={e}>{e}</Tag>
                    ))}
                    {identifiedEvents.length > 20 ? (
                      <Text type="secondary">…共 {identifiedEvents.length} 个</Text>
                    ) : null}
                  </div>
                ) : null}
              </>
            ) : (
              <>
                {currentStepMeta.description ? (
                  <div style={{ marginBottom: 12 }}>
                    <Text>{currentStepMeta.description}</Text>
                  </div>
                ) : null}
                <div style={{ marginBottom: 12 }}>
                  <Text type="secondary">分析主体：</Text>
                  {selectedSubjectNames.length > 0 ? (
                    selectedSubjectNames.map((n) => (
                      <Tag key={n} color="blue">
                        {n}
                      </Tag>
                    ))
                  ) : (
                    <Text type="warning">尚未确定主体，请先完成「风险事件识别」</Text>
                  )}
                </div>
                <div style={{ marginBottom: 12 }}>
                  {currentStepInfo.summary ? (
                    <Text>{currentStepInfo.summary}</Text>
                  ) : (
                    <Text type="secondary">点击下方按钮执行本步分析。</Text>
                  )}
                  {currentStepInfo.error ? (
                    <div>
                      <Text type="danger">{currentStepInfo.error}</Text>
                    </div>
                  ) : null}
                </div>
                <Button
                  type="primary"
                  loading={currentStepInfo.status === 'running'}
                  disabled={!stepRunnable || runStatus === 'running'}
                  onClick={handleRunCurrentStep}
                >
                  {currentStepInfo.status === 'completed' ? '重新执行本步' : '执行本步'}
                </Button>
              </>
            )}
          </ProCard>

          {/* 当前步骤对应的分析结果展示（风险事件识别步骤下不展示面板） */}
          {currentPanelKey ? PANEL_COMPONENTS[currentPanelKey] : null}
        </>
      </PageContainer>
  );
};

export default CollaborativeSupervisionPage;
