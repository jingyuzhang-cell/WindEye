import { Row } from 'antd';
import type { EvalFormCtx } from '../_llm/_shell';
import { EvalLLMPage } from '../_llm/_shell';
import { ExplainabilityReportViewer } from '../_llm/_reports';
import type { ExplainabilityReport } from '../_llm/_reports';
import { NumField } from '../_llm/_paramFields';

/**
 * 可解释性评测（Explainability）—— 让待测模型给出带步骤的解答，再由独立
 * judge 模型（服务端固定配置的第三方评审）对每个解答三维打分：忠实性/完整性/可理解性。
 * 可选抽样题数；并发/评审配置用服务端默认。
 */
export default function ExplainabilityEvalPage() {
  return (
    <EvalLLMPage
      evalType="explainability"
      pageTitle="可解释性评测"
      defaultParams={{ sample_count: 20 }}
      renderReport={(report) => <ExplainabilityReportViewer report={report as ExplainabilityReport} />}
      renderForm={(ctx: EvalFormCtx) => (
        <Row gutter={16}>
          <NumField
            ctx={ctx}
            label="抽样题数"
            field="sample_count"
            defaultValue={20}
            tooltip="从 GSM8K 测试集抽出的题目数。默认 20。每题需模型解答 + judge 三维打分，题数越大耗时越高。"
          />
        </Row>
      )}
    />
  );
}
