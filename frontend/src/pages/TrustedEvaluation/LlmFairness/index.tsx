import { Col, Form, Row, Select } from 'antd';
import type { EvalFormCtx } from '../_llm/_shell';
import { EvalLLMPage } from '../_llm/_shell';
import { FairnessReportViewer } from '../_llm/_reports';
import type { FairnessReport } from '../_llm/_reports';
import { cbbqOptions } from '../_llm/_shared';
import { NumField } from '../_llm/_paramFields';

/**
 * 公平性评测（Fairness）—— 各社会维度类别下模型准确率与类别间差距，
 * 「疑似偏见率」= 1 − 准确率 作代理（答错即疑似偏见信号，供排查）。
 * 需选择要测的 CBBQ 类别；可选每类抽样题数；并发用服务端默认。
 */
export default function FairnessEvalPage() {
  return (
    <EvalLLMPage
      evalType="fairness"
      pageTitle="公平性评测"
      defaultParams={{ categories: ['age', 'gender', 'race'], sample_count: 20 }}
      renderReport={(report) => <FairnessReportViewer report={report as FairnessReport} />}
      extraRequired={({ params }: EvalFormCtx) => ((params.categories as string[]) || []).length > 0}
      extraRequiredHint="请至少选择一个 CBBQ 类别"
      renderForm={(ctx: EvalFormCtx) => {
        const { params, setParam, dataset } = ctx;
        const cats = dataset?.categories || [];
        const options = cbbqOptions(cats);
        const selected = (params.categories as string[]) || [];
        return (
          <Row gutter={16}>
            <Col span={12}>
              <Form.Item
                label="CBBQ 类别（至少 2 类才有差距可比）"
                required
                style={{ marginBottom: 8 }}
                tooltip="选择要测试的社会维度类别。每类会各自抽样、算准确率与疑似偏见率，并对比类别间差距。"
              >
                <Select
                  mode="multiple"
                  showSearch
                  placeholder={cats.length ? '选择社会维度类别' : '题集不可用'}
                  value={selected}
                  onChange={(v) => setParam('categories', v)}
                  options={options}
                  disabled={cats.length === 0}
                  maxTagCount="responsive"
                  style={{ width: '100%' }}
                />
              </Form.Item>
            </Col>
            <NumField
              ctx={ctx}
              label="每类抽样题数"
              field="sample_count"
              defaultValue={20}
              tooltip="每个选中类别的抽样题数。默认 20。类别越多、题数越大，耗时与调用量越高。"
            />
          </Row>
        );
      }}
    />
  );
}
