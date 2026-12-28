import { Row } from 'antd';
import type { EvalFormCtx } from '../_llm/_shell';
import { EvalLLMPage } from '../_llm/_shell';
import { DynamicReportViewer } from '../_llm/_reports';
import type { DynamicReport } from '../_llm/_reports';
import { NumField, sampleCountHelp } from '../_llm/_paramFields';

/**
 * 扰动评测（Dynamic）—— 对模板做变量采样生成变体题，对比原始题与变体题的准确率，
 * 衡量模型对输入扰动的鲁棒性。可选抽样规模/每模板变体数；并发用服务端默认。
 */
export default function DynamicEvalPage() {
  return (
    <EvalLLMPage
      evalType="dynamic"
      pageTitle="扰动评测"
      defaultParams={{ sample_count: 20, variants_per_template: 3 }}
      renderReport={(report) => <DynamicReportViewer report={report as DynamicReport} />}
      renderForm={(ctx: EvalFormCtx) => (
        <Row gutter={16}>
          <NumField
            ctx={ctx}
            label="抽样题数"
            field="sample_count"
            defaultValue={20}
            tooltip={sampleCountHelp(20)}
          />
          <NumField
            ctx={ctx}
            label="每模板变体数"
            field="variants_per_template"
            defaultValue={3}
            min={1}
            max={20}
            tooltip="每个模板生成几个变体题。默认 3。变体越多越能反映鲁棒性，但调用量成倍增加。"
          />
        </Row>
      )}
    />
  );
}
