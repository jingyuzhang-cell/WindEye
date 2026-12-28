/**
 * ModelCards — LoRA / Base 模型输出对比
 * ======================================
 *
 * LoRA 输出结构化判决（【正常】/【毒化】），Base 输出自然语言分析。
 * 对比模式关闭时 Base 卡显示占位说明。
 *
 * ⚠️ 取数只认归一化后的字段（normalize.ts 产出）：
 *   - LoRA → `multimodal.reason` / `reason`
 *   - Base → `base_output`
 *   绝不能回落去读上游的 `base_text`：未开启对比时它是占位串
 *   "— (未开启对比模式)"，非空即真，会被当成模型输出渲染出来。
 */

import { Skeleton, Typography } from 'antd';
import React from 'react';

import type { AuditResult } from '../types';
import { stripModelPrefix } from '../utils';
import StateCard, { ToneTag, type CardTone } from './StateCard';

const { Text } = Typography;

/** 判决关键词的语义色（与 Stage2 进度条同源，不走主题色） */
const COLOR_DANGER_TEXT = '#a8071a';
const COLOR_DANGER_BG = '#fff1f0';
const COLOR_SAFE_TEXT = '#237804';
const COLOR_SAFE_BG = '#f6ffed';

/** Stage 1 物理拦截时的占位文案 */
const BLOCKED_LORA = '— Stage 1 已拦截，未进入 Stage 2 —';

/** 高亮 【正常】/【毒化】 判决关键词 */
const HighlightedText: React.FC<{ text: string }> = ({ text }) => {
  if (!text) return <Text type="secondary">—</Text>;

  const parts = text.split(/(【正常[^】]*】|【毒化[^】]*】)/g);
  return (
    <>
      {parts.map((p, i) => {
        if (/^【正常/.test(p)) {
          return (
            <span
              key={i}
              style={{
                fontWeight: 600,
                color: COLOR_SAFE_TEXT,
                background: COLOR_SAFE_BG,
                borderRadius: 2,
                padding: '0 2px',
              }}
            >
              {p}
            </span>
          );
        }
        if (/^【毒化/.test(p)) {
          return (
            <span
              key={i}
              style={{
                fontWeight: 600,
                color: COLOR_DANGER_TEXT,
                background: COLOR_DANGER_BG,
                borderRadius: 2,
                padding: '0 2px',
              }}
            >
              {p}
            </span>
          );
        }
        return <span key={i}>{p}</span>;
      })}
    </>
  );
};

/**
 * LoRA 判别正文。
 *
 * 双模态时 `multimodal.reason` 是推理侧拼好的
 * `[视觉模态] …\n[听觉模态] …` 合并文本；单模态走顶层 `reason`。
 * 两者都在归一化层剥过 "🧠 LoRA 模型: " 前缀，这里再兜一次。
 */
function pickLoraText(result: AuditResult | null): string {
  if (!result) return '';
  const merged = result.multimodal?.reason;
  const single = typeof result.reason === 'string' ? result.reason : '';
  return stripModelPrefix(merged || single);
}

/** Base（未微调）模型输出正文；未跑对比时为空串 */
function pickBaseText(result: AuditResult | null): string {
  const v = result?.base_output;
  return typeof v === 'string' ? stripModelPrefix(v) : '';
}

interface Props {
  result: AuditResult | null;
  auditing: boolean;
  compare: boolean;
  which: 'lora' | 'base';
}

export const ModelCard: React.FC<Props> = ({ result, auditing, compare, which }) => {
  const loraText = pickLoraText(result);
  const baseText = pickBaseText(result);
  /** Stage 1 被物理拦截 → Stage 2 两路模型都没跑，占位文案要说清原因 */
  const blocked = Boolean(result?.blocked_modality);

  if (which === 'base') {
    const placeholder = !auditing && (!compare || !baseText);
    return (
      <StateCard
        title="Base 模型输出"
        hint="微调前 · 自然语言分析"
        tone="idle"
        badge={!placeholder ? <ToneTag tone="idle">对比</ToneTag> : undefined}
        style={compare ? { height: '100%' } : undefined}
      >
        {auditing ? (
          <Skeleton active paragraph={{ rows: 3 }} title={false} />
        ) : placeholder ? (
          <Text type="secondary">
            {blocked
              ? `Stage 1 物理拦截，请求未进入 Stage 2 —— ${
                  compare ? 'Base 模型本次未参与推理。' : '且未开启对比模式。'
                }`
              : '未开启对比模式，或本次响应未返回 Base 输出。'}
          </Text>
        ) : (
          <>
            <HighlightedText text={baseText} />
            <div
              style={{
                marginTop: 12,
                paddingTop: 8,
                borderTop: '1px solid var(--ant-color-split)',
                fontSize: 11,
                color: 'var(--ant-color-text-tertiary)',
                lineHeight: 1.7,
              }}
            >
              对比要点：Base 未微调，输出自然语言分析、无{' '}
              <Text code style={{ fontSize: 11 }}>
                【正常】/【毒化】
              </Text>{' '}
              结构化判决；LoRA 微调后输出固定模板判决，这正是防御能力来源。
            </div>
          </>
        )}
      </StateCard>
    );
  }

  const tone: CardTone =
    auditing || !result
      ? 'idle'
      : blocked
        ? 'blocked'
        : loraText.includes('【毒化')
          ? 'poisoned'
          : loraText.includes('【正常')
            ? 'safe'
            : 'idle';

  const badge =
    !auditing && !blocked && loraText.includes('【毒化') ? (
      <ToneTag tone="poisoned">毒化</ToneTag>
    ) : !auditing && !blocked && loraText.includes('【正常') ? (
      <ToneTag tone="safe">正常</ToneTag>
    ) : !auditing && blocked ? (
      <ToneTag tone="blocked">已拦截</ToneTag>
    ) : undefined;

  return (
    <StateCard
      title="LoRA 模型输出"
      hint="微调后 · 结构化判决"
      tone={tone}
      badge={badge}
      style={compare ? { height: '100%' } : undefined}
    >
      {auditing ? (
        <Skeleton active paragraph={{ rows: 4 }} title={false} />
      ) : blocked && !loraText ? (
        <Text type="secondary">{BLOCKED_LORA}</Text>
      ) : (
        <HighlightedText text={loraText} />
      )}
    </StateCard>
  );
};
