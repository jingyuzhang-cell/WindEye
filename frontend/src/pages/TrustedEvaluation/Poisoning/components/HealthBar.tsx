/**
 * HealthBar — 推理链路健康状态条
 * ==============================
 *
 * 展示三段链路的状态：
 *   浏览器 → 大项目后端（本服务） → 推理 API（Linux 4090D）
 *
 * ⚠️ 与旧版的差异：
 *   旧版 /health 由推理 API 直接返回（有 stage1_vision 等模型位），
 *   集成后 /api/v1/poisoning/health 由**大项目后端**返回，
 *   上游的模型加载细节被收进 upstream 字段。
 *   因此这里展示的是「链路可达性 + 上游元信息」，而不是逐模型打点。
 */

import { ApiOutlined, ReloadOutlined } from '@ant-design/icons';
import { ProCard } from '@ant-design/pro-components';
import { Badge, Button, Space, Tag, Tooltip, Typography } from 'antd';
import React from 'react';

import { HEALTH_LABEL } from '../constants';
import type { HealthState } from '../types';
import { baseName } from '../utils';

const { Text } = Typography;

interface Props {
  health: HealthState;
  /** 手动刷新（来自 useHealth().refresh） */
  onRefresh?: () => void | Promise<void>;
}

/** 键值对（设备 / max_new_tokens / 版本） */
const KV: React.FC<{ k: string; v: string }> = ({ k, v }) => (
  <Text type="secondary" style={{ fontSize: 12 }}>
    {k}{' '}
    <Text code style={{ fontSize: 12 }}>
      {v}
    </Text>
  </Text>
);

const HealthBar: React.FC<Props> = ({ health, onRefresh }) => {
  const { status, loading, upstream, upstream_base, error, local_samples } = health;

  const badgeStatus =
    status === 'ok' ? 'success' : status === 'degraded' ? 'warning' : status === 'down' ? 'error' : 'default';

  /**
   * 本地样本目录（后端"根目录自动择优"的结果）。
   *
   * 样本没放对时 `/testdata/*` 会原样转发到推理服务，失败往往表现为
   * 推理侧的解码错误 —— 在这里直接标出来，省得又去怀疑模型。
   */
  const sampleTip = local_samples
    ? [
        `选中的目录：${local_samples.dir}`,
        `存在：${local_samples.exists ? '是' : '否'}　文件数：${local_samples.files}`,
        local_samples.presets_json ? 'presets.json：有' : 'presets.json：无（用上游预设）',
        ...(local_samples.candidates ?? []).map(
          (c) => `${c.is_dataset ? '✔' : '·'} ${c.path}${c.exists ? '' : '（不存在）'}`,
        ),
      ].join('\n')
    : '';

  return (
    <ProCard
      bordered
      size="small"
      bodyStyle={{ padding: '8px 16px' }}
      style={{ marginBottom: 12 }}
    >
      <Space size={16} wrap>
        <Badge
          status={badgeStatus}
          text={
            <Text strong style={{ fontSize: 12 }}>
              {HEALTH_LABEL[status]}
            </Text>
          }
        />

        <Text type="secondary" style={{ fontSize: 12 }}>
          via{' '}
          <Text code style={{ fontSize: 11 }}>
            {upstream_base || '—'}
          </Text>
        </Text>

        {upstream.reachable ? (
          <>
            <Text type="secondary">|</Text>
            <KV k="设备" v={upstream.device ?? '—'} />
            <KV k="max_new_tokens" v={String(upstream.max_new_tokens ?? '—')} />
            {upstream.model_version ? <KV k="模型" v={upstream.model_version} /> : null}
            {typeof upstream.latency_ms === 'number' ? (
              <KV k="延迟" v={`${upstream.latency_ms}ms`} />
            ) : null}
          </>
        ) : (
          <>
            <Tag color="error" style={{ fontSize: 11 }}>
              <ApiOutlined /> 推理服务不可达
            </Tag>
            {upstream.error ? (
              <Tooltip title={upstream.error}>
                <Text
                  type="secondary"
                  style={{ fontSize: 12, maxWidth: '38ch' }}
                  ellipsis
                >
                  {upstream.error}
                </Text>
              </Tooltip>
            ) : null}
          </>
        )}

        {local_samples ? (
          <>
            <Text type="secondary">|</Text>
            {local_samples.exists ? (
              <Tooltip title={<span style={{ whiteSpace: 'pre-wrap' }}>{sampleTip}</span>}>
                <span>
                  <KV
                    k="本地样本"
                    v={`${baseName(local_samples.dir)} · ${local_samples.files}${
                      local_samples.presets_json ? ' · presets.json' : ''
                    }`}
                  />
                </span>
              </Tooltip>
            ) : (
              <Tooltip title={<span style={{ whiteSpace: 'pre-wrap' }}>{sampleTip}</span>}>
                <Tag color="warning" style={{ fontSize: 11 }}>
                  本地样本未就绪（将转发推理服务）
                </Tag>
              </Tooltip>
            )}
          </>
        ) : null}

        {error ? (
          <Tooltip title={error}>
            <Tag color="error" style={{ fontSize: 11 }}>
              后端异常
            </Tag>
          </Tooltip>
        ) : null}

        <Button
          size="small"
          type="link"
          icon={<ReloadOutlined />}
          loading={loading}
          onClick={() => void onRefresh?.()}
          style={{ marginLeft: 'auto', fontSize: 12 }}
        >
          刷新
        </Button>
      </Space>
    </ProCard>
  );
};

export default HealthBar;
