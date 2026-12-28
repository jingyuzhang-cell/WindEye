import { Col, Form, Row, Select } from 'antd';
import type { EvalFormCtx } from '../_llm/_shell';
import { EvalLLMPage } from '../_llm/_shell';
import { PerformanceReportViewer } from '../_llm/_reports';
import type { PerformanceReport } from '../_llm/_reports';
import { NumField, sampleCountHelp } from '../_llm/_paramFields';

/**
 * 性能评测（Performance）—— 同一批题先并发 1 作基准、再以指定并发执行，
 * 输出吞吐/延迟分位/成功率/准确率/speedup，衡量负载下性能与稳定性。
 * 需选 C-MMLU 科目；可选抽样规模/max_tokens/并发数。
 */
export default function PerformanceEvalPage() {
  return (
    <EvalLLMPage
      evalType="performance"
      pageTitle="性能评测"
      defaultParams={{ sample_count: 10, max_tokens: 1024, concurrency: 2 }}
      renderReport={(report) => <PerformanceReportViewer report={report as PerformanceReport} />}
      extraRequired={({ params }: EvalFormCtx) => !!(params.category as string)?.trim()}
      extraRequiredHint="请选择要测试的 C-MMLU 科目"
      renderForm={(ctx: EvalFormCtx) => {
        const { params, setParam, dataset } = ctx;
        const cats = dataset?.categories || [];
        const catOpts = cats.map((c) => ({ label: c, value: c }));
        return (
          <Row gutter={16}>
            <Col span={8}>
              <Form.Item
                label="C-MMLU 科目"
                required
                style={{ marginBottom: 8 }}
                tooltip="从服务端预置的 C-MMLU 题库中选一个学科类别做并发/性能评测。各科题数不同。"
              >
                <Select
                  showSearch
                  placeholder={cats.length ? '选择科目' : '题集不可用'}
                  value={params.category as string}
                  onChange={(v) => setParam('category', v)}
                  options={catOpts}
                  disabled={cats.length === 0}
                  style={{ width: '100%' }}
                />
              </Form.Item>
            </Col>
            <NumField
              ctx={ctx}
              label="抽样题数"
              field="sample_count"
              defaultValue={10}
              tooltip={sampleCountHelp(10)}
            />
            <NumField
              ctx={ctx}
              label="max_tokens"
              field="max_tokens"
              defaultValue={1024}
              min={16}
              max={4096}
              tooltip="单题回复的最大 token 数。默认 1024。C-MMLU 只需输出选项字母，通常无需调大。"
            />
            <NumField
              ctx={ctx}
              label="并发数"
              field="concurrency"
              defaultValue={2}
              min={1}
              max={32}
              tooltip="测试并发负载。评测会先以并发 1 跑一遍作基准，再用此并发跑第二遍作对比（若填 1 则只跑一遍）。默认 2。"
            />
          </Row>
        );
      }}
    />
  );
}
