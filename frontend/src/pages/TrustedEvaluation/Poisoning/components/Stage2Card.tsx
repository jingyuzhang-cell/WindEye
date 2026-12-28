/**
 * Stage2Card — Stage 2 语义层 / 跨模态一致性结果
 * ==============================================
 *
 * 推理侧的 Stage 2 是同一个判别头（detect_head + LoRA），三种形态：
 *   双模态    → 跨模态一致性（图文 / 文音语义对齐）
 *   仅图/仅音 → 该模态的语义判别
 *   Stage 1 拦截 → 压根没跑，卡片显示"未触发"
 *
 * 置信度语义：
 *   confidence 是判别头的**毒化概率** [0,1]
 *   is_poisoned=true  → 红色进度条填充到 confidence
 *   is_poisoned=false → 绿色进度条填充到 1-confidence（即「安全度」）
 *
 * ⚠️ 进度条刻意写死红/绿语义色（危险=红 / 安全=绿），不走 antd 主题色 ——
 *    用主题色（拂晓蓝）会丢失「红=危险」的直觉。
 *    注意这与股票涨跌的红绿约定无关，是通用危险/安全语义色。
 */

import { Alert, Progress, Skeleton, Table, Tag, Typography } from 'antd';
import React from 'react';

import { pct, thresholdText } from '../utils';
import type { AuditResult, Stage2Verdict } from '../types';
import StateCard, { ToneTag, type CardTone } from './StateCard';

const { Text } = Typography;

/** 危险 / 安全语义色 */
const COLOR_DANGER = '#cf1322';
const COLOR_SAFE = '#389e0d';

interface Props {
  result: AuditResult | null;
  auditing: boolean;
}

interface DetailRow {
  key: string;
  modality: string;
  verdict: Stage2Verdict | null;
}

/** 单模态下"一致 / 不一致"的说法不成立，换成"投毒 / 正常" */
function summaryText(v: Stage2Verdict): string {
  const conf = pct(v.confidence);
  const head = v.cross_modal
    ? v.is_poisoned
      ? '不一致'
      : '一致'
    : v.is_poisoned
      ? '投毒'
      : '正常';
  return conf === '—' ? head : `${head} · ${conf}`;
}

const Stage2Card: React.FC<Props> = ({ result, auditing }) => {
  const verdict = result?.multimodal ?? null;
  const blockedModality = result?.blocked_modality ?? null;

  const tone: CardTone =
    auditing || !result
      ? 'idle'
      : verdict
        ? verdict.is_poisoned
          ? 'poisoned'
          : 'safe'
        : 'idle';

  const badge = auditing ? (
    <ToneTag tone="idle">推理中</ToneTag>
  ) : !result ? undefined : !verdict ? (
    <ToneTag tone="idle">{blockedModality ? '已阻断' : '未触发'}</ToneTag>
  ) : verdict.is_poisoned ? (
    <ToneTag tone="poisoned">{verdict.cross_modal ? '不一致' : '投毒'}</ToneTag>
  ) : (
    <ToneTag tone="safe">{verdict.cross_modal ? '一致' : '正常'}</ToneTag>
  );

  const conf = verdict?.confidence ?? null;
  const detected = verdict?.is_poisoned ?? false;
  const fill = typeof conf === 'number' ? (detected ? conf : 1 - conf) : 0;

  /** 双模态时推理侧会各回一份明细，便于看出是哪一路把置信度拉高的 */
  const details: DetailRow[] = [
    { key: 'vision', modality: '视觉', verdict: result?.vision_stage2 ?? null },
    { key: 'audio', modality: '听觉', verdict: result?.audio_stage2 ?? null },
  ];
  const hasDetails = details.some((d) => d.verdict);

  return (
    <StateCard
      title="Stage 2: 跨模态一致性"
      hint={verdict && !verdict.cross_modal ? '单模态语义判别' : '图文 / 文音语义对齐校验'}
      tone={tone}
      badge={badge}
    >
      {auditing ? (
        <Skeleton active paragraph={{ rows: 2 }} title={false} />
      ) : !result ? (
        <Text type="secondary">—</Text>
      ) : !verdict ? (
        <Text type="secondary">
          {blockedModality
            ? `Stage 1 已在「${blockedModality === 'vision' ? '视觉' : '听觉'}」模态物理拦截，请求未进入 Stage 2。`
            : '本次未触发 Stage 2 —— 请求未完成，或响应里没有语义判别结果。'}
        </Text>
      ) : (
        <div>
          {typeof result?.stage2_label === 'string' && result.stage2_label ? (
            <Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 8 }}>
              {result.stage2_label}
            </Text>
          ) : null}

          <Text>{summaryText(verdict)}</Text>

          {typeof conf === 'number' ? (
            <div style={{ marginTop: 8 }}>
              <Progress
                percent={Number((fill * 100).toFixed(2))}
                strokeColor={detected ? COLOR_DANGER : COLOR_SAFE}
                size="small"
                format={(p) => `${(p ?? 0).toFixed(2)}%`}
              />
              <div
                style={{
                  fontSize: 11,
                  color: 'var(--ant-color-text-tertiary)',
                  marginTop: -4,
                }}
              >
                {detected ? '毒化概率 (confidence)' : '安全度 (1 − confidence)'}
                <Text type="secondary" style={{ fontSize: 11, marginLeft: 8 }}>
                  阈值 {thresholdText(verdict.threshold)}
                </Text>
              </div>
            </div>
          ) : null}

          {verdict.model ? (
            <div style={{ marginTop: 8 }}>
              <Text type="secondary" style={{ fontSize: 12 }}>
                判别模型{' '}
                <Text code style={{ fontSize: 11 }}>
                  {verdict.model}
                </Text>
              </Text>
            </div>
          ) : null}

          {hasDetails ? (
            <Table<DetailRow>
              size="small"
              showHeader
              pagination={false}
              style={{ marginTop: 10 }}
              dataSource={details}
              columns={[
                { title: '模态', dataIndex: 'modality', width: 72 },
                {
                  title: '语义判别',
                  dataIndex: 'verdict',
                  width: 130,
                  render: (v: Stage2Verdict | null) =>
                    v ? (
                      <Text type={v.is_poisoned ? 'danger' : undefined}>
                        {v.is_poisoned ? '投毒' : '正常'}
                      </Text>
                    ) : (
                      <Text type="secondary">未参与</Text>
                    ),
                },
                {
                  title: '毒化概率',
                  dataIndex: 'verdict',
                  width: 110,
                  render: (v: Stage2Verdict | null) =>
                    v ? pct(v.confidence) : <Text type="secondary">—</Text>,
                },
                {
                  title: '模型判决原文',
                  dataIndex: 'verdict',
                  render: (v: Stage2Verdict | null) =>
                    v?.reason ? (
                      <Text style={{ fontSize: 12 }}>{v.reason}</Text>
                    ) : (
                      <Text type="secondary">—</Text>
                    ),
                },
              ]}
            />
          ) : null}

          {verdict.reason ? (
            <Alert
              type={detected ? 'error' : 'success'}
              showIcon
              style={{ marginTop: 10, fontSize: 12 }}
              message={verdict.cross_modal ? '跨模态判别依据' : '判别依据'}
              description={<span style={{ whiteSpace: 'pre-wrap' }}>{verdict.reason}</span>}
            />
          ) : null}

          {verdict.top_label ? (
            <div style={{ marginTop: 8, fontSize: 12 }}>
              <Text type="secondary">头部标签 </Text>
              <Text strong>{verdict.top_label}</Text>
              <Tag color={detected ? 'red' : 'green'} style={{ marginLeft: 8 }}>
                {pct(verdict.top_score)}
              </Tag>
              {verdict.top2_label ? (
                <>
                  <Text type="secondary"> · </Text>
                  <Text>{verdict.top2_label}</Text>
                  <Text type="secondary"> {pct(verdict.top2_score)}</Text>
                </>
              ) : null}
            </div>
          ) : null}
        </div>
      )}
    </StateCard>
  );
};

export default Stage2Card;
