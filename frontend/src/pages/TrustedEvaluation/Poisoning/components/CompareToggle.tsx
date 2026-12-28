/**
 * CompareToggle — Base vs LoRA 对比模式开关
 * ==========================================
 *
 * 开启后会额外关闭 LoRA adapter 再生成一次（base_audit），响应时间翻倍。
 * 用途：验证微调确实带来了结构化判决能力。
 */

import { ClockCircleOutlined } from '@ant-design/icons';
import { ProCard } from '@ant-design/pro-components';
import { Alert, Space, Switch, Typography } from 'antd';
import React from 'react';

const { Text } = Typography;

interface Props {
  value: boolean;
  onChange: (v: boolean) => void;
  disabled?: boolean;
}

const CompareToggle: React.FC<Props> = ({ value, onChange, disabled }) => (
  <div>
    <ProCard
      bordered
      size="small"
      bodyStyle={{ padding: '10px 12px' }}
      style={{
        borderColor: value ? 'var(--ant-color-primary)' : undefined,
        background: value ? 'var(--ant-color-primary-bg)' : undefined,
        cursor: disabled ? 'not-allowed' : 'pointer',
        opacity: disabled ? 0.6 : 1,
      }}
      onClick={() => {
        if (!disabled) onChange(!value);
      }}
    >
      <Space align="start" size={12} style={{ width: '100%' }}>
        <Switch
          checked={value}
          disabled={disabled}
          // 点击开关自身时不冒泡到卡片，避免双重切换
          onClick={(_v, e) => e.stopPropagation()}
          onChange={onChange}
        />
        <div style={{ flex: 1 }}>
          <Text strong style={{ fontSize: 13, display: 'block' }}>
            开启 Base vs LoRA 对比模式
          </Text>
          <Text type="secondary" style={{ fontSize: 12, lineHeight: 1.6 }}>
            同时输出微调前的 Base 模型结果（关闭 LoRA adapter 生成）。
            LoRA 输出结构化判决，Base 输出自然语言分析，用于验证微调效果。
          </Text>
        </div>
      </Space>
    </ProCard>

    {value ? (
      <Alert
        type="warning"
        showIcon
        icon={<ClockCircleOutlined />}
        style={{ marginTop: 8, fontSize: 12 }}
        message="对比模式需要跑两次生成，响应时间约为单次的两倍"
      />
    ) : null}
  </div>
);

export default CompareToggle;
