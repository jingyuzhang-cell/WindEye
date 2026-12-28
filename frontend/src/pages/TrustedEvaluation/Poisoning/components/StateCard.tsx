/**
 * StateCard — 结果卡片通用外壳
 * ============================
 *
 * 四态配色（语义色，与大项目主色解耦，由 antd ConfigProvider 决定实际色值）：
 *   blocked  模态级检出        → 红
 *   poisoned 跨模态检出不一致  → 红
 *   safe     全链路放行        → 绿
 *   error    异常              → 中性
 *   idle     未开始 / 未参与   → 中性
 *
 * ⚠️ 颜色只用 antd 语义 token，不写死十六进制，保证与大项目主题一致。
 */

import { ProCard } from '@ant-design/pro-components';
import { Tag } from 'antd';
import React from 'react';

export type CardTone = 'blocked' | 'poisoned' | 'safe' | 'error' | 'idle';

/** 卡片左侧强调条颜色（antd 预设色名 → CSS 变量） */
const TONE_BORDER: Record<CardTone, string> = {
  blocked: 'var(--ant-color-error)',
  poisoned: 'var(--ant-color-error)',
  safe: 'var(--ant-color-success)',
  error: 'var(--ant-color-text-quaternary)',
  idle: 'var(--ant-color-border)',
};

const TONE_TAG: Record<CardTone, string> = {
  blocked: 'error',
  poisoned: 'error',
  safe: 'success',
  error: 'default',
  idle: 'default',
};

interface Props {
  title: React.ReactNode;
  tone?: CardTone;
  /** 标题右侧的小标签 */
  badge?: React.ReactNode;
  /** 标题下方的灰色说明 */
  hint?: React.ReactNode;
  children: React.ReactNode;
  /** 正文是否用等宽字体（模型输出 / JSON） */
  mono?: boolean;
  /** 正文是否保留换行 */
  preWrap?: boolean;
  style?: React.CSSProperties;
}

const StateCard: React.FC<Props> = ({
  title,
  tone = 'idle',
  badge,
  hint,
  children,
  mono,
  preWrap = true,
  style,
}) => {
  return (
    <ProCard
      title={
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
          <span
            aria-hidden
            style={{
              display: 'inline-block',
              width: 3,
              height: 14,
              borderRadius: 2,
              background: TONE_BORDER[tone],
            }}
          />
          <span style={{ fontWeight: 600 }}>{title}</span>
          {hint ? (
            <span
              style={{ fontWeight: 400, fontSize: 12, color: 'var(--ant-color-text-tertiary)' }}
            >
              {hint}
            </span>
          ) : null}
        </span>
      }
      extra={badge}
      bordered
      size="small"
      style={{ marginBottom: 12, ...style }}
      bodyStyle={{
        padding: '12px 16px',
        fontSize: mono ? 12 : 14,
        lineHeight: 1.7,
        fontFamily: mono ? 'var(--ant-font-family-code)' : undefined,
        whiteSpace: preWrap ? 'pre-wrap' : undefined,
        wordBreak: 'break-word',
      }}
    >
      {children}
    </ProCard>
  );
};

export default StateCard;

/** 自定义文案的小标签（tone 决定颜色，children 决定文案） */
export const ToneTag: React.FC<{ tone?: CardTone; children: React.ReactNode }> = ({
  tone = 'idle',
  children,
}) => <Tag color={TONE_TAG[tone]}>{children}</Tag>;
