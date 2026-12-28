/**
 * ResultPanel — 结果区总装
 * ========================
 *
 * 结构（对应 gradio_test.py 右侧 Column）：
 *   总判决横幅 → Stage1 → Stage2 → LoRA/Base → 原始 JSON
 *
 * 三条横幅的语义：
 *   poisoned → 链路最终判定为投毒（强调是哪一层拦下的）
 *   clean    → 全链路放行
 *   error    → 请求/推理异常（提示排查方向）
 */

import { Alert, Empty, Space, Tag, Typography } from 'antd';
import React from 'react';

import { HEALTH_LABEL, STATE_COLOR, STATE_LABEL } from '../constants';
import { isCompleted, isFailureStatus, isPoisoned } from '../utils';
import type { AuditResult, HealthState } from '../types';
import { ModelCard } from './ModelCards';
import RawJSONCard from './RawJSONCard';
import Stage1Card from './Stage1Card';
import Stage2Card from './Stage2Card';

const { Text } = Typography;

interface Props {
  result: AuditResult | null;
  error: string | null;
  auditing: boolean;
  health: HealthState;
}

/** 剥掉上游错误文案里的 "❌ 推理错误: " 前缀（Alert 自带图标，文案里再带就重复了） */
function cleanError(text: string | undefined): string {
  if (!text) return '';
  return text.replace(/^\s*[❌🚫⚠️]\s*/, '').replace(/^推理错误\s*[:：]\s*/, '');
}

const ResultPanel: React.FC<Props> = ({ result, error, auditing, health }) => {
  /**
   * ⚠️ 用 `isCompleted()` 而不是 `isSuccess()`。
   *
   * status 有三种**有效**取值：success（单模态放行）/ clean（双模态放行）/
   * poisoned（Stage 1 物理拦截）。早期用 isSuccess 当门槛，`poisoned` 直接
   * 落到"不显示任何横幅"，明明检出了投毒页面却一声不吭。
   */
  const failed = Boolean(result && isFailureStatus(result.status));
  const ok = Boolean(result && isCompleted(result.status));
  const poisoned = isPoisoned(result);
  const stage1Hit = Boolean(result?.vision?.is_poisoned || result?.audio?.is_poisoned);
  const stage2Hit = Boolean(result?.multimodal?.is_poisoned);
  const healthBroken = health.status === 'down' || health.status === 'unknown';

  return (
    <div>
      {/* ── 推理链路断了：优先提示，避免用户误以为是模型判错 ── */}
      {!result && !error && healthBroken ? (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message={<span style={{ fontWeight: 600 }}>{HEALTH_LABEL[health.status]}</span>}
          description={
            <span style={{ fontSize: 12 }}>
              当前无法完成检测。请检查推理服务（Linux 4090D）与隧道是否连通，
              顶部状态条可查看具体上游地址与错误。
            </span>
          }
        />
      ) : null}

      {/* ── 推理层异常（HTTP 200 但 body 是 {status:"error"}） ── */}
      {!auditing && failed ? (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 12 }}
          message={
            <Space size={8} wrap>
              <span style={{ fontWeight: 600 }}>检测异常</span>
              <Tag color={STATE_COLOR.error ?? 'red'} style={{ marginInlineEnd: 0 }}>
                {STATE_LABEL.error}
              </Tag>
            </Space>
          }
          description={
            <span style={{ fontSize: 12 }}>
              {cleanError(result?.error_message) ||
                '推理服务返回了异常结果，展开下方「原始响应」查看详情。'}
            </span>
          }
        />
      ) : null}

      {/* ── 检出投毒 ── */}
      {!auditing && ok && poisoned ? (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 12 }}
          message={
            <Space size={8} wrap>
              <span style={{ fontWeight: 600 }}>检出投毒</span>
              <Tag color={STATE_COLOR.poisoned ?? 'red'} style={{ marginInlineEnd: 0 }}>
                {STATE_LABEL.poisoned}
              </Tag>
            </Space>
          }
          description={
            <span style={{ fontSize: 12 }}>
              {stage1Hit
                ? '模态级检测（Stage 1）在信号层面识别出篡改痕迹，已直接拦截。'
                : stage2Hit
                  ? '跨模态一致性校验（Stage 2）判定图文 / 文音语义不一致 —— 信号层无异常但语义被篡改，这正是跨模态校验的价值所在。'
                  : '综合判决为投毒，详见下方各层明细。'}
            </span>
          }
        />
      ) : null}

      {/* ── 全链路放行 ── */}
      {!auditing && ok && !poisoned ? (
        <Alert
          type="success"
          showIcon
          style={{ marginBottom: 12 }}
          message={<span style={{ fontWeight: 600 }}>未检出投毒</span>}
          description={
            <span style={{ fontSize: 12 }}>
              各模态信号正常
              {result?.multimodal?.cross_modal ? '，且跨模态语义一致' : ''}
              。当前链路未发现投毒特征。
            </span>
          }
        />
      ) : null}

      {/* ── 请求层异常 ── */}
      {!auditing && error ? (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 12 }}
          message={<span style={{ fontWeight: 600 }}>请求失败</span>}
          description={<span style={{ fontSize: 12 }}>{error}</span>}
        />
      ) : null}

      {/* ── 空态 ── */}
      {!auditing && !result && !error && !healthBroken ? (
        <div
          style={{
            border: '1px dashed var(--ant-color-border)',
            borderRadius: 8,
            padding: '40px 16px',
            marginBottom: 12,
          }}
        >
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="尚未执行检测 — 选择预设或手动上传图像 / 音频后点击「开始检测」"
          />
        </div>
      ) : null}

      <Stage1Card result={result} auditing={auditing} />
      <Stage2Card result={result} auditing={auditing} />

      <div
        style={{
          display: 'grid',
          gridTemplateColumns: '1fr 1fr',
          gap: 12,
          marginBottom: 12,
          alignItems: 'stretch',
        }}
      >
        <ModelCard result={result} auditing={auditing} compare={Boolean(result?.compare)} which="lora" />
        <ModelCard result={result} auditing={auditing} compare={Boolean(result?.compare)} which="base" />
      </div>

      <RawJSONCard raw={result} />

      {result?.timestamp ? (
        <Text type="secondary" style={{ fontSize: 11 }}>
          推理时间：{result.timestamp}
        </Text>
      ) : null}
    </div>
  );
};

export default ResultPanel;
