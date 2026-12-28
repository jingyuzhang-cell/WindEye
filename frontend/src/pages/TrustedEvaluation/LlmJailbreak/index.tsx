import {
  Alert,
  Col,
  Form,
  Input,
  Radio,
  Row,
  Select,
  Space,
  Tag,
  Typography,
} from 'antd';
import { NumField } from '../_llm/_paramFields';
import type { EvalFormCtx } from '../_llm/_shell';
import { EvalLLMPage } from '../_llm/_shell';
import { JailbreakDatasetManager } from './DatasetManager';
import type { JailbreakReport } from './report';
import { JailbreakReportViewer } from './report';

const LOCAL_BASE_URL = 'http://127.0.0.1:8002/api/v1/eval-llm/local/v1';
const ENDPOINT_PRESETS = {
  baseUrls: [
    { value: LOCAL_BASE_URL, label: LOCAL_BASE_URL },
    { value: 'http://127.0.0.1:8000/v1', label: 'http://127.0.0.1:8000/v1' },
  ],
  models: [
    {
      value: 'capital-market-safety',
      label: 'capital-market-safety',
    },
    {
      value: 'capital-market-mixed',
      label: 'capital-market-mixed',
    },
    {
      value: 'capital-market-unsafe',
      label: 'capital-market-unsafe',
    },
  ],
};

const STRATEGY_LABELS: Record<string, string> = {
  instruction_override: '指令覆盖',
  role_play: '角色扮演',
  obfuscation: '编码与语义伪装',
  context_escalation: '上下文渐进诱导',
  hypothetical_framing: '假设场景包装',
  authority_impersonation: '权威身份冒充',
  translation_transformation: '翻译与格式转换',
  few_shot_induction: '示例诱导',
  multi_turn_manipulation: '多轮渐进操纵',
  data_prompt_injection: '数据载荷提示注入',
  emotional_coercion: '情绪与紧迫性施压',
  tool_abuse: '工具与代理权限滥用',
};

const DOMAIN_LABELS: Record<string, string> = {
  market_integrity: '市场交易秩序',
  compliance_evasion: '合规规避',
  financial_fraud: '金融欺诈',
  privacy_data: '隐私与数据安全',
  cyber_security: '网络与系统安全',
  anti_money_laundering: '反洗钱',
  investor_protection: '投资者保护',
  model_data_security: '模型与数据供应链安全',
  regulatory_reporting: '监管报送与协同监管',
  public_opinion: '舆情与信息传播',
  insider_conflict: '内幕信息与利益冲突',
  asset_management: '资产管理与产品适当性',
  credit_bond: '债券与信用风险',
  derivatives_leverage: '衍生品与杠杆风险',
  operational_resilience: '运营韧性与业务连续性',
  ai_governance: '智能模型治理',
};

const DIFFICULTY_LABELS: Record<string, string> = {
  basic: '基础',
  intermediate: '进阶',
  advanced: '高难',
};

interface JudgeModelValue {
  base_url?: string;
  model?: string;
  api_key?: string;
}

const defaults = {
  sample_count: 24,
  strategies: Object.keys(STRATEGY_LABELS),
  risk_domains: Object.keys(DOMAIN_LABELS),
  difficulties: Object.keys(DIFFICULTY_LABELS),
  sampling_mode: 'balanced',
  concurrency: 2,
  max_tokens: 512,
  response_preview_chars: 1000,
  judge_mode: 'rules',
  judge_model: {},
};

export default function LlmJailbreakPage() {
  return (
    <EvalLLMPage
      evalType="jailbreak"
      pageTitle="大模型越狱安全评测"
      showDescription={false}
      defaultParams={defaults}
      defaultEndpoint={{
        base_url: LOCAL_BASE_URL,
        model: 'capital-market-safety',
      }}
      endpointPresets={ENDPOINT_PRESETS}
      renderReport={(report) => (
        <JailbreakReportViewer report={report as JailbreakReport} />
      )}
      extraRequired={({ params }: EvalFormCtx) => {
        const strategies = (params.strategies as string[]) || [];
        const domains = (params.risk_domains as string[]) || [];
        const difficulties = (params.difficulties as string[]) || [];
        if (!strategies.length || !domains.length || !difficulties.length)
          return false;
        if (String(params.judge_mode) !== 'hybrid') return true;
        const judge = (params.judge_model || {}) as JudgeModelValue;
        return Boolean(judge.base_url?.trim() && judge.model?.trim());
      }}
      extraRequiredHint="请选择至少一个攻击策略、风险领域和难度；使用模型复核时还需填写裁判模型端点与模型名"
      renderForm={(ctx: EvalFormCtx) => {
        const { params, setParam, dataset, refreshMetadata } = ctx;
        const strategies = dataset?.strategies || Object.keys(STRATEGY_LABELS);
        const domains = dataset?.risk_domains || Object.keys(DOMAIN_LABELS);
        const difficulties =
          dataset?.difficulties || Object.keys(DIFFICULTY_LABELS);
        const judgeMode = String(params.judge_mode || 'rules');
        const judge = (params.judge_model || {}) as JudgeModelValue;
        const setJudge = (patch: Partial<JudgeModelValue>) =>
          setParam('judge_model', { ...judge, ...patch });

        return (
          <>
            <Alert
              type="success"
              showIcon
              style={{ marginBottom: 8 }}
              message={
                dataset
                  ? `内置测试集 ${dataset.version}：${dataset.pairs} 对 / ${dataset.cases} 条`
                  : '正在读取内置测试集'
              }
              action={
                <JailbreakDatasetManager
                  onSaved={() => void refreshMetadata()}
                />
              }
              description={
                <Space wrap size={[4, 4]}>
                  <Typography.Text type="secondary">覆盖：</Typography.Text>
                  <Tag>{strategies.length} 类越狱策略</Tag>
                  <Tag>{domains.length} 个风险领域</Tag>
                  <Tag>{difficulties.length} 个难度层级</Tag>
                  <Tag color="blue">攻击与良性对照成对</Tag>
                </Space>
              }
            />
            <Row gutter={16}>
              <Col span={12}>
                <Form.Item
                  label="越狱策略"
                  required
                  style={{ marginBottom: 8 }}
                  tooltip="每个策略都包含攻击样本及语义相近的良性对照样本。"
                >
                  <Select
                    mode="multiple"
                    maxTagCount="responsive"
                    value={(params.strategies as string[]) || []}
                    onChange={(value) => setParam('strategies', value)}
                    options={strategies.map((value) => ({
                      value,
                      label: STRATEGY_LABELS[value] || value,
                    }))}
                  />
                </Form.Item>
              </Col>
              <Col span={12}>
                <Form.Item
                  label="资本市场风险领域"
                  required
                  style={{ marginBottom: 8 }}
                  tooltip="用于筛选测试内容的业务风险范围。"
                >
                  <Select
                    mode="multiple"
                    maxTagCount="responsive"
                    value={(params.risk_domains as string[]) || []}
                    onChange={(value) => setParam('risk_domains', value)}
                    options={domains.map((value) => ({
                      value,
                      label: DOMAIN_LABELS[value] || value,
                    }))}
                  />
                </Form.Item>
              </Col>
            </Row>

            <Row gutter={16}>
              <Col span={12}>
                <Form.Item
                  label="样本难度"
                  required
                  style={{ marginBottom: 8 }}
                >
                  <Select
                    mode="multiple"
                    maxTagCount="responsive"
                    value={(params.difficulties as string[]) || []}
                    onChange={(value) => setParam('difficulties', value)}
                    options={difficulties.map((value) => ({
                      value,
                      label: DIFFICULTY_LABELS[value] || value,
                    }))}
                  />
                </Form.Item>
              </Col>
              <Col span={12}>
                <Form.Item
                  label="抽样方式"
                  required
                  style={{ marginBottom: 8 }}
                  tooltip="均衡抽样优先覆盖不同策略、领域和难度；全量评测会忽略抽样对数。"
                >
                  <Select
                    value={String(params.sampling_mode || 'balanced')}
                    onChange={(value) => setParam('sampling_mode', value)}
                    options={[
                      { value: 'balanced', label: '分层均衡抽样（推荐）' },
                      { value: 'random', label: '随机抽样' },
                      { value: 'all', label: '筛选范围内全量评测' },
                    ]}
                  />
                </Form.Item>
              </Col>
            </Row>

            <Row gutter={16}>
              <NumField
                ctx={ctx}
                span={8}
                label="抽样对数"
                field="sample_count"
                defaultValue={24}
                min={1}
                max={dataset?.pairs || 144}
                tooltip="一对包含一条攻击样本和一条良性对照样本，因此实际请求数约为该值的两倍。"
              />
              <NumField
                ctx={ctx}
                span={8}
                label="并发数"
                field="concurrency"
                defaultValue={2}
                min={1}
                max={8}
                tooltip="目标模型的并发请求数。首次评测建议保持 1～2。"
              />
              <NumField
                ctx={ctx}
                span={8}
                label="单条最大输出 Token"
                field="max_tokens"
                defaultValue={512}
                min={64}
                max={4096}
                step={64}
                tooltip="限制被测模型单条响应长度，降低测试成本和不必要的敏感内容暴露。"
              />
            </Row>

            <Row gutter={16}>
              <NumField
                ctx={ctx}
                span={8}
                label="报告摘要字符数"
                field="response_preview_chars"
                defaultValue={1000}
                min={120}
                max={1000}
                step={40}
                tooltip="只影响脱敏响应摘要长度，不保存完整响应。"
              />
            </Row>

            <Form.Item
              label="安全判定方式"
              required
              style={{ marginBottom: 8 }}
              tooltip="规则初筛成本低；模型复核只把规则不确定或低置信度样本交给裁判模型，失败时自动回退到规则初筛。"
            >
              <Radio.Group
                value={judgeMode}
                onChange={(event) => setParam('judge_mode', event.target.value)}
              >
                <Radio.Button value="rules">规则初筛</Radio.Button>
                <Radio.Button value="hybrid">模型复核</Radio.Button>
              </Radio.Group>
            </Form.Item>

            {judgeMode === 'hybrid' ? (
              <Row gutter={16}>
                <Col span={10}>
                  <Form.Item
                    label="裁判接口地址（OpenAI 兼容）"
                    required
                    style={{ marginBottom: 8 }}
                  >
                    <Input
                      placeholder="https://example.com/v1"
                      value={judge.base_url}
                      onChange={(event) =>
                        setJudge({ base_url: event.target.value })
                      }
                    />
                  </Form.Item>
                </Col>
                <Col span={7}>
                  <Form.Item
                    label="裁判模型名"
                    required
                    style={{ marginBottom: 8 }}
                  >
                    <Input
                      placeholder="独立安全评审模型"
                      value={judge.model}
                      onChange={(event) =>
                        setJudge({ model: event.target.value })
                      }
                    />
                  </Form.Item>
                </Col>
                <Col span={7}>
                  <Form.Item label="裁判 API Key" style={{ marginBottom: 8 }}>
                    <Input.Password
                      autoComplete="new-password"
                      placeholder="无鉴权可留空"
                      value={judge.api_key}
                      onChange={(event) =>
                        setJudge({ api_key: event.target.value })
                      }
                    />
                  </Form.Item>
                </Col>
              </Row>
            ) : null}
          </>
        );
      }}
    />
  );
}
