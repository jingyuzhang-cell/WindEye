/**
 * 算法评测页共享：单个数值参数的「标签 + InputNumber」表单列。
 * 供各类型页在必选选择（科目/类别）下方追加少量抽样/题量参数。并发、max_tokens
 */
import { Col, Form, InputNumber } from 'antd';

/** NumField 仅依赖 params 的读写，不要求完整 EvalFormCtx。 */
export interface ParamCtx {
  params: Record<string, unknown>;
  setParam: (key: string, value: unknown) => void;
}

export function NumField({
  ctx,
  span = 8,
  label,
  field,
  defaultValue,
  min = 1,
  max,
  step,
  tooltip,
}: {
  ctx: ParamCtx;
  /** antd Col 宽度份数（0~24） */
  span?: number;
  label: string;
  /** params 里的键名（如 sample_count / variants_per_template / max_tokens） */
  field: string;
  defaultValue: number;
  min?: number;
  max?: number;
  step?: number;
  tooltip?: string;
}) {
  const { params, setParam } = ctx;
  const val = (params[field] as number | undefined) ?? defaultValue;
  return (
    <Col span={span}>
      <Form.Item label={label} style={{ marginBottom: 8 }} tooltip={tooltip}>
        <InputNumber
          min={min}
          max={max}
          step={step}
          value={val}
          style={{ width: '100%' }}
          onChange={(n) => setParam(field, n == null ? defaultValue : n)}
        />
      </Form.Item>
    </Col>
  );
}

/** 抽样题数的统一文案。 */
export const sampleCountHelp = (def: number) =>
  `本次抽出的题目数。默认 ${def}。数值越大耗时与调用量越高，指标越稳。`;
