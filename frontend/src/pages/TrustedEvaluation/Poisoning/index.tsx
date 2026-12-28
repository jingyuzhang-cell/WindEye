/**
 * 4.5 多模态投毒检测（Dual-Layer Poisoning Defense）
 * ==================================================
 *
 * 归属：安全可信评测 / trusted-evaluation / poisoning
 * 路由：/trusted-evaluation/poisoning
 *
 * 双层防御：
 *   Stage 1 — 模态级检测（图像 / 音频各自分类）
 *   Stage 2 — 跨模态一致性（图文 / 文音语义对齐，LoRA 判别）
 *
 * 数据流：
 *   浏览器 → 大项目后端（FastAPI /api/v1/poisoning/*） → HTTP → 推理 API（Linux 4090D）
 *
 * 本文件只负责编排与渲染，真实逻辑在 service.ts。
 */

import { PageContainer } from '@ant-design/pro-components';
import { Alert, Button, Col, Row, Space, Typography } from 'antd';
import React from 'react';

import AudioInput from './components/AudioInput';
import CompareToggle from './components/CompareToggle';
import HealthBar from './components/HealthBar';
import ImageInput from './components/ImageInput';
import PresetBar from './components/PresetBar';
import ResultPanel from './components/ResultPanel';
import TextQueryInput from './components/TextQueryInput';

import { DEFAULT_TEXT, FLIP_TEXT } from './constants';
import { useAudit } from './hooks/useAudit';
import useHealth from './hooks/useHealth';
import type { AuditFormState } from './types';

const { Text, Paragraph } = Typography;

const PoisoningPage: React.FC = () => {
  const health = useHealth();
  const { auditing, error, result, health: healthAtSubmit, submit, reset } = useAudit(health.health);

  const [form, setForm] = React.useState<AuditFormState>({
    file: null,
    previewUrl: '',
    audio: null,
    audioUrl: '',
    text: DEFAULT_TEXT,
    compare: false,
  });

  const patch = React.useCallback((partial: Partial<AuditFormState>) => {
    setForm((prev) => ({ ...prev, ...partial }));
  }, []);

  /** 在同一个 setState 里回收旧 objectURL，避免内存泄漏 */
  const bindFile = React.useCallback(
    (file: File | null, key: 'file' | 'audio', urlKey: 'previewUrl' | 'audioUrl') => {
      setForm((prev) => {
        if (prev[urlKey]) URL.revokeObjectURL(prev[urlKey]);
        if (!file) return { ...prev, [key]: null, [urlKey]: '' };
        return { ...prev, [key]: file, [urlKey]: URL.createObjectURL(file) };
      });
    },
    [],
  );

  /** 卸载时回收剩余 URL */
  React.useEffect(() => {
    return () => {
      setForm((prev) => {
        if (prev.previewUrl) URL.revokeObjectURL(prev.previewUrl);
        if (prev.audioUrl) URL.revokeObjectURL(prev.audioUrl);
        return prev;
      });
    };
  }, []);

  // 单模态也能检测：图 / 音各自走 /audit/vision 与 /audit/audio
  const ready = Boolean(form.file || form.audio);
  const dualReady = Boolean(form.file && form.audio);
  const healthBroken = health.health.status === 'down' || health.health.status === 'unknown';

  return (
    <PageContainer
      title="投毒评测"
      subTitle="双层防御：模态级检测（Stage 1）+ 跨模态一致性校验（Stage 2）"
      extra={
        <Space>
          {(result || error) && (
            <Button onClick={reset} disabled={auditing}>
              清空结果
            </Button>
          )}
          <Button
            type="primary"
            loading={auditing}
            disabled={!ready || healthBroken}
            onClick={() => void submit(form)}
          >
            {auditing ? '检测中…' : '开始评测'}
          </Button>
        </Space>
      }
    >
      <HealthBar health={health.health} onRefresh={health.refresh} />

      {!ready && !auditing ? (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12, fontSize: 12 }}
          message="请至少提供图像或音频"
          description={
            <span style={{ fontSize: 12 }}>
              只有图或只有音时执行单模态检测（Stage 1 物理安检 + 该模态的语义判别）；
              同时提供图 + 音才会追加跨模态一致性校验（Stage 2）。
            </span>
          }
        />
      ) : null}

      {ready && !dualReady && !auditing ? (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12, fontSize: 12 }}
          message="当前为单模态检测"
          description={
            <span style={{ fontSize: 12 }}>
              补齐另一模态后，将自动走 /audit/multimodal 追加 Stage 2 跨模态一致性校验。
            </span>
          }
        />
      ) : null}

      <Row gutter={16}>
        {/* ── 左：输入区 ─────────────────────────────────────────── */}
        <Col span={10}>
          <Space direction="vertical" size={16} style={{ width: '100%' }}>
            <PresetBar
              disabled={auditing}
              onPick={(preset, files) => {
                setForm((prev) => {
                  if (prev.previewUrl) URL.revokeObjectURL(prev.previewUrl);
                  if (prev.audioUrl) URL.revokeObjectURL(prev.audioUrl);
                  // 单模态预设只会带来其中一个 File，另一个模态留空
                  return {
                    ...prev,
                    file: files.image,
                    previewUrl: files.image ? URL.createObjectURL(files.image) : '',
                    audio: files.audio,
                    audioUrl: files.audio ? URL.createObjectURL(files.audio) : '',
                    text: preset.textQuery || DEFAULT_TEXT,
                  };
                });
              }}
            />

            <ImageInput
              file={form.file}
              previewUrl={form.previewUrl}
              disabled={auditing}
              onChange={(file) => bindFile(file, 'file', 'previewUrl')}
            />

            <AudioInput
              file={form.audio}
              audioUrl={form.audioUrl}
              disabled={auditing}
              onChange={(file) => bindFile(file, 'audio', 'audioUrl')}
            />

            <TextQueryInput
              value={form.text}
              disabled={auditing}
              onChange={(text) => patch({ text })}
            />

            <CompareToggle
              value={form.compare}
              disabled={auditing}
              onChange={(compare) => patch({ compare })}
            />

            <div
              style={{
                padding: '8px 10px',
                borderRadius: 6,
                background: 'var(--ant-color-fill-quaternary)',
                border: '1px dashed var(--ant-color-border)',
                fontSize: 12,
                color: 'var(--ant-color-text-secondary)',
              }}
            >
              <Text strong>一致性翻转测试</Text>
              <Paragraph style={{ margin: '4px 0 6px', fontSize: 12 }}>
                把文本改成与图像语义互斥的内容，Stage 2 应判定为投毒：
              </Paragraph>
              <Button size="small" disabled={auditing} onClick={() => patch({ text: FLIP_TEXT })}>
                填入翻转文本
              </Button>
            </div>
          </Space>
        </Col>

        {/* ── 右：结果区 ─────────────────────────────────────────── */}
        <Col span={14}>
          <ResultPanel
            result={result}
            error={error}
            auditing={auditing}
            health={healthAtSubmit ?? health.health}
          />
        </Col>
      </Row>
    </PageContainer>
  );
};

export default PoisoningPage;
