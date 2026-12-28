/**
 * Stage1Card — Stage 1 模态级检测结果
 * ====================================
 *
 * 展示视觉 / 听觉两个模态各自的物理层结论：
 *   is_poisoned + confidence + 检出模型 + top1/top2 标签
 *
 * 命中任一模态 → 整条链路标记为「模态级检出」。
 */

import { Skeleton, Table, Typography } from 'antd';
import React from 'react';

import { pct, stage1Summary, thresholdText } from '../utils';
import type { AuditResult, Stage1Detection } from '../types';
import StateCard, { ToneTag } from './StateCard';

const { Text } = Typography;

interface Props {
  result: AuditResult | null;
  auditing: boolean;
}

interface Row {
  key: string;
  modality: string;
  det: Stage1Detection | null;
}

const Stage1Card: React.FC<Props> = ({ result, auditing }) => {
  const rows: Row[] = [
    { key: 'vision', modality: '视觉', det: result?.vision ?? null },
    { key: 'audio', modality: '听觉', det: result?.audio ?? null },
  ];

  const anyPoisoned = rows.some((r) => r.det?.is_poisoned);
  const anyHit = rows.some((r) => r.det);

  const tone = auditing || !result ? 'idle' : anyPoisoned ? 'blocked' : anyHit ? 'safe' : 'idle';

  const badge = auditing ? (
    <ToneTag tone="idle">检测中</ToneTag>
  ) : !result ? undefined : anyPoisoned ? (
    <ToneTag tone="blocked">检出篡改</ToneTag>
  ) : anyHit ? (
    <ToneTag tone="safe">通过</ToneTag>
  ) : undefined;

  /**
   * 推理侧自己的结论文案（stage1_label）。
   *
   * 单模态端点被 Stage 1 拦截时只回 `{status,stage,alert}`，
   * 没有 stage1_label，这里就地补一句，避免标题行空着。
   */
  const blockedModality = result?.blocked_modality;
  const upstreamLabel =
    typeof result?.stage1_label === 'string' && result.stage1_label
      ? result.stage1_label
      : blockedModality
        ? `未通过：Stage 1 物理安检在「${blockedModality === 'vision' ? '视觉' : '听觉'}」模态拦截`
        : result
          ? 'Stage 1 物理安检通过'
          : '';

  return (
    <StateCard
      title="Stage 1: 模态级检测"
      hint="文本 / 图像 / 音频 独立分类"
      tone={tone}
      badge={badge}
    >
      {auditing ? (
        <Skeleton active paragraph={{ rows: 2 }} title={false} />
      ) : !result ? (
        <Text type="secondary">—</Text>
      ) : (
        <>
          <Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 8 }}>
            {upstreamLabel}
          </Text>
          <Table<Row>
            size="small"
            pagination={false}
            showHeader
            dataSource={rows}
            columns={[
              {
                title: '模态',
                dataIndex: 'modality',
                width: 72,
              },
              {
                title: '结论',
                dataIndex: 'det',
                width: 140,
                render: (det: Stage1Detection | null) =>
                  det ? (
                    <Text type={det.is_poisoned ? 'danger' : undefined} strong={det.is_poisoned}>
                      {stage1Summary(det)}
                    </Text>
                  ) : (
                    <Text type="secondary">未参与</Text>
                  ),
              },
              {
                title: '检出模型',
                dataIndex: 'det',
                width: 150,
                render: (det: Stage1Detection | null) =>
                  det?.model ? (
                    <Text code style={{ fontSize: 11 }}>
                      {det.model}
                    </Text>
                  ) : (
                    <Text type="secondary">—</Text>
                  ),
              },
              {
                title: '判定依据',
                dataIndex: 'det',
                render: (det: Stage1Detection | null) =>
                  det ? (
                    <span style={{ fontSize: 12 }}>
                      <Text strong>{det.top_label || '—'}</Text>
                      {typeof det.top_score === 'number' ? (
                        <Text type="secondary"> {pct(det.top_score)}</Text>
                      ) : null}
                      {det.top2_label ? (
                        <>
                          <Text type="secondary"> · </Text>
                          <Text>{det.top2_label}</Text>
                          {typeof det.top2_score === 'number' ? (
                            <Text type="secondary"> {pct(det.top2_score)}</Text>
                          ) : null}
                        </>
                      ) : null}
                    </span>
                  ) : (
                    <Text type="secondary">—</Text>
                  ),
              },
              {
                title: '阈值',
                dataIndex: 'det',
                width: 72,
                render: (det: Stage1Detection | null) => (
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {thresholdText(det?.threshold)}
                  </Text>
                ),
              },
            ]}
          />
          {anyHit && !anyPoisoned ? (
            <Text type="secondary" style={{ fontSize: 11, display: 'block', marginTop: 8 }}>
              检测头只输出 argmax（通过 / 拦截），不返回概率，故置信度列显示"—"。
            </Text>
          ) : null}
        </>
      )}
    </StateCard>
  );
};

export default Stage1Card;
