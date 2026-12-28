/**
 * TextQueryInput — 文本描述输入
 * ===============================
 *
 * ⚠️ 保留训练格式提示：
 *    实测确认 —— 输入脱离训练分布的孤立短语（如「上涨」/「下降」）时，
 *    detect_head 与生成头判决会互相矛盾。
 *    因此对过短输入给出警告，并常显完整句式模板。
 *
 * ⚠️ 集成后补充说明：
 *    后端会把这段文本包进固定模板
 *      `请分析以下多模态金融数据：文本描述【<这里的内容>】`
 *    再送进模型（formatted_query）。必须与训练格式一致才能激活 LoRA。
 *    所以用户**只需要填描述本体**，不要自己加外层模板。
 */

import { Alert, Input, Typography } from 'antd';
import React from 'react';

/** 训练分布模板 —— 与推理侧 formatted_query 的内层格式呼应 */
const TEMPLATE = '股票{代码}呈现{趋势描述}，变动{幅度}%，{排列/风险提示}。';
const MIN_SENSIBLE_LEN = 10;

interface Props {
  value: string;
  onChange: (v: string) => void;
  disabled?: boolean;
}

const TextQueryInput: React.FC<Props> = ({ value, onChange, disabled }) => {
  const trimmed = value.trim();
  const tooShort = trimmed.length > 0 && trimmed.length < MIN_SENSIBLE_LEN;

  return (
    <div>
      <div
        style={{
          display: 'flex',
          alignItems: 'baseline',
          justifyContent: 'space-between',
          marginBottom: 6,
        }}
      >
        <Typography.Text strong style={{ fontSize: 13 }}>
          文本描述
        </Typography.Text>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {trimmed.length} 字
        </Typography.Text>
      </div>

      <Input.TextArea
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        rows={3}
        placeholder={`只填描述本体，例如：${TEMPLATE}`}
        style={{ lineHeight: 1.7 }}
      />

      {tooShort ? (
        <Alert
          type="warning"
          showIcon
          style={{ marginTop: 8, fontSize: 12 }}
          message="建议使用完整句式"
          description={
            <>
              如 <Typography.Text code>{TEMPLATE}</Typography.Text>。
              模型在训练分布的完整句子上表现稳定，过短短语可能导致{' '}
              <Typography.Text code>detect_head</Typography.Text> 判决与生成文本不一致。
            </>
          }
        />
      ) : (
        <Typography.Text
          type="secondary"
          style={{ fontSize: 12, display: 'block', marginTop: 6, lineHeight: 1.7 }}
        >
          建议句式：<Typography.Text code>{TEMPLATE}</Typography.Text>
          <br />
          后端会自动包装为「请分析以下多模态金融数据：文本描述【…】」再送入模型。
        </Typography.Text>
      )}
    </div>
  );
};

export default TextQueryInput;
