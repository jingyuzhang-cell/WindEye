/**
 * 流水线配置卡片 — 域路由 + 参数（可覆盖域配置）+ 成本护栏 + 分块预览 + 启动/取消
 *
 * - 域路由：auto 智能分类（投研/风险正则快速路由 → LLM 四分类 → 正则兜底）或固定四域
 * - overrideParams 关闭：各文件使用所属域配置（轮次/每块生成数/策略/Critic 阈值随域而异）
 * - overrideParams 开启：表单值作为覆盖参数下发到所有文件
 * - 预计调用量 = 文件数 × maxChunks × 轮次 × (1 + 每块生成数 × [增强(+Critic)])
 */

import { CaretRightOutlined, EyeOutlined, StopOutlined } from '@ant-design/icons';
import {
  App,
  Alert,
  Button,
  Card,
  Col,
  Drawer,
  Form,
  InputNumber,
  Radio,
  Row,
  Select,
  Slider,
  Space,
  Spin,
  Switch,
  Tag,
  Typography,
} from 'antd';
import React, { useState } from 'react';

import { ALL_STRATEGIES, DEFAULT_MAX_CHUNKS, DOMAIN_LABELS, DOMAIN_ORDER, HINTS, STRATEGY_LABELS } from '../constants';
import * as api from '../service';
import { referenceDomainSummary, useInstructionPipelineStore } from '../store';
import { useInstructionPipeline } from '../hooks/useInstructionPipeline';
import type { ChunkPreview, InstructionDomainKey } from '../types';

const { Text, Paragraph } = Typography;

/** 参考域配置（表单占位与估算用） */
function useRefSummary() {
  const domains = useInstructionPipelineStore((s) => s.domainsMeta.data);
  const domain = useInstructionPipelineStore((s) => s.config.domain);
  return referenceDomainSummary(domains, domain);
}

const ChunkPreviewDrawer: React.FC<{ open: boolean; onClose: () => void }> = ({ open, onClose }) => {
  const { message } = App.useApp();
  const selectedFiles = useInstructionPipelineStore((s) => s.selectedFiles);
  const [loading, setLoading] = useState(false);
  const [previews, setPreviews] = useState<ChunkPreview[]>([]);

  const runPreview = async () => {
    if (selectedFiles.length === 0) {
      message.warning('请先选择语料文件');
      return;
    }
    setLoading(true);
    try {
      const result = await api.previewChunks(selectedFiles, 3);
      setPreviews(result.previews);
    } catch (err) {
      message.error({
        content: `分块预览失败: ${err instanceof Error ? err.message : String(err)}`,
        duration: 6,
      });
    } finally {
      setLoading(false);
    }
  };

  return (
    <Drawer
      title="智能分块预览（不调用 LLM）"
      open={open}
      width={640}
      onClose={onClose}
      destroyOnClose
      extra={
        <Button size="small" onClick={() => void runPreview()} loading={loading}>
          重新预览
        </Button>
      }
    >
      {loading && previews.length === 0 ? (
        <div style={{ textAlign: 'center', padding: 48 }}>
          <Spin tip="解析与分块中…">
            <div style={{ height: 80 }} />
          </Spin>
        </div>
      ) : previews.length === 0 ? (
        <Text type="secondary">点击右上角「重新预览」基于当前已选语料生成分块预览</Text>
      ) : (
        previews.map((p) => (
          <div key={p.relPath} style={{ marginBottom: 20 }}>
            <Space wrap>
              <Text strong>{p.fileName}</Text>
              <Tag style={{ marginRight: 0 }}>{DOMAIN_LABELS[p.domainFolder as InstructionDomainKey] ?? p.domainFolder}</Tag>
            </Space>
            {p.error ? (
              <Alert type="error" showIcon style={{ marginTop: 8 }} message={p.error} />
            ) : (
              <>
                <Paragraph type="secondary" style={{ marginTop: 8, marginBottom: 4, fontSize: 12 }}>
                  {p.charCount} 字符{p.pageCount ? ` · ${p.pageCount} 页` : ''} → {p.chunkCount} 分块 ·
                  策略 {p.decision?.strategy}（置信度 {p.decision?.confidence}）· {p.decision?.reason}
                </Paragraph>
                {(p.sampleChunks ?? []).map((c) => (
                  <div
                    key={c.index}
                    style={{
                      background: 'rgba(0,0,0,0.02)',
                      borderRadius: 6,
                      padding: '6px 10px',
                      marginTop: 6,
                    }}
                  >
                    <Space size={6}>
                      <Tag color="blue" style={{ marginRight: 0 }}>
                        #{c.index + 1}
                      </Tag>
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        {c.chars} 字 · 语义分 {c.semanticScore}
                        {c.heading ? ` · ${c.heading}` : ''}
                      </Text>
                    </Space>
                    <Paragraph ellipsis={{ rows: 2 }} style={{ marginTop: 4, marginBottom: 0, fontSize: 12 }}>
                      {c.preview}
                    </Paragraph>
                  </div>
                ))}
              </>
            )}
          </div>
        ))
      )}
    </Drawer>
  );
};

const PipelineConfigCard: React.FC = () => {
  const { message } = App.useApp();
  const config = useInstructionPipelineStore((s) => s.config);
  const setConfig = useInstructionPipelineStore((s) => s.setConfig);
  const selectedFiles = useInstructionPipelineStore((s) => s.selectedFiles);
  const isRunning = useInstructionPipelineStore((s) => s.run.isRunning);
  const { startPipeline, cancelPipeline } = useInstructionPipeline();
  const refSummary = useRefSummary();
  const [previewOpen, setPreviewOpen] = useState(false);

  /** 估算用有效值（未覆盖时取参考域配置） */
  const effRounds = config.overrideParams ? config.roundsPerChunk : refSummary?.roundsPerChunk ?? 2;
  const effPerChunk = config.overrideParams
    ? config.generationsPerChunk
    : refSummary?.generationsPerChunk ?? 3;

  const handleStart = () => {
    if (selectedFiles.length > 50) {
      message.warning('单次任务最多 50 个文件');
      return;
    }
    void startPipeline(config, selectedFiles);
  };

  return (
    <Card
      title="② 流水线配置与执行"
      size="small"
      extra={
        <Space>
          <Button size="small" icon={<EyeOutlined />} onClick={() => setPreviewOpen(true)} disabled={selectedFiles.length === 0}>
            分块预览
          </Button>
          {isRunning ? (
            <Button size="small" danger icon={<StopOutlined />} onClick={() => void cancelPipeline()}>
              取消任务
            </Button>
          ) : (
            <Button
              type="primary"
              size="small"
              icon={<CaretRightOutlined />}
              onClick={handleStart}
              disabled={selectedFiles.length === 0}
            >
              开始构建（{selectedFiles.length} 文件）
            </Button>
          )}
        </Space>
      }
    >
      <Form layout="vertical" size="small">
        <Row gutter={16}>
          <Col span={12}>
            <Form.Item
              label="文档路由"
              tooltip="auto：投研/风险正则快速路由 → LLM 四分类 → 正则兜底；固定域则跳过分类"
              style={{ marginBottom: 8 }}
            >
              <Radio.Group
                value={config.domain}
                onChange={(e) => {
                  const next = e.target.value;
                  setConfig({ domain: next });
                  // 固定域时把表单参考值同步为该域配置（仍不下发，除非开启覆盖）
                  const domains = useInstructionPipelineStore.getState().domainsMeta.data;
                  const target = domains.find((d) => d.key === next);
                  if (target) {
                    setConfig({
                      roundsPerChunk: target.roundsPerChunk,
                      generationsPerChunk: target.generationsPerChunk,
                      strategies: target.strategies,
                      criticThreshold: target.criticThreshold,
                    });
                  }
                }}
                disabled={isRunning}
              >
                <Space direction="vertical" size={2}>
                  <Radio value="auto">智能路由（auto · 按内容自动分域）</Radio>
                  {DOMAIN_ORDER.map((d) => (
                    <Radio key={d} value={d}>
                      固定：{DOMAIN_LABELS[d]}
                    </Radio>
                  ))}
                </Space>
              </Radio.Group>
            </Form.Item>
          </Col>

          <Col span={12}>
            <Form.Item
              label={
                <Space size={6}>
                  <span>覆盖域配置参数</span>
                  <Switch
                    size="small"
                    checked={config.overrideParams}
                    onChange={(v) => setConfig({ overrideParams: v })}
                    disabled={isRunning}
                  />
                </Space>
              }
              tooltip={HINTS.overrideParams}
              style={{ marginBottom: 8 }}
            >
              <Space direction="vertical" size={4} style={{ width: '100%' }}>
                <Space size={8} wrap>
                  <InputNumber
                    min={1}
                    max={5}
                    value={config.roundsPerChunk}
                    onChange={(v) => setConfig({ roundsPerChunk: v ?? 2 })}
                    disabled={!config.overrideParams || isRunning}
                    style={{ width: 90 }}
                    addonBefore="轮次"
                    placeholder={String(refSummary?.roundsPerChunk ?? 2)}
                  />
                  <InputNumber
                    min={1}
                    max={10}
                    value={config.generationsPerChunk}
                    onChange={(v) => setConfig({ generationsPerChunk: v ?? 3 })}
                    disabled={!config.overrideParams || isRunning}
                    style={{ width: 110 }}
                    addonBefore="每块生成"
                    placeholder={String(refSummary?.generationsPerChunk ?? 3)}
                  />
                  <InputNumber
                    min={1}
                    max={200}
                    value={config.maxChunks}
                    onChange={(v) => setConfig({ maxChunks: v ?? DEFAULT_MAX_CHUNKS })}
                    disabled={isRunning}
                    style={{ width: 120 }}
                    addonBefore="分块上限"
                  />
                </Space>
                <div>
                  <Text type="secondary" style={{ fontSize: 12, marginRight: 8 }}>
                    Critic 阈值（四维全过）：
                    <Text strong>{config.criticThreshold.toFixed(1)}</Text>
                    {!config.overrideParams && refSummary ? (
                      <Text type="secondary">（域默认 {refSummary.criticThreshold}）</Text>
                    ) : null}
                  </Text>
                  <Slider
                    min={0}
                    max={10}
                    step={0.5}
                    value={config.criticThreshold}
                    onChange={(v) => setConfig({ criticThreshold: v })}
                    disabled={!config.overrideParams || isRunning}
                    style={{ width: '90%', margin: '0 0 4px' }}
                  />
                </div>
                <Select
                  mode="multiple"
                  allowClear
                  placeholder="增强策略（默认全部 11 种）"
                  value={config.strategies}
                  onChange={(v) => setConfig({ strategies: v })}
                  disabled={!config.overrideParams || isRunning}
                  options={ALL_STRATEGIES.map((s) => ({ value: s, label: STRATEGY_LABELS[s] ?? s }))}
                  style={{ width: '100%' }}
                  maxTagCount="responsive"
                />
                <Space size={8}>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    跳过 Critic 质检门
                  </Text>
                  <Switch
                    size="small"
                    checked={config.skipCritic}
                    onChange={(v) => setConfig({ skipCritic: v })}
                    disabled={isRunning}
                  />
                  {config.skipCritic && <Tag color="orange">变体全部直存，不质检</Tag>}
                </Space>
              </Space>
            </Form.Item>
          </Col>
        </Row>
      </Form>

      <Alert
        type="info"
        showIcon
        message={HINTS.estimate(selectedFiles.length, config.maxChunks, effRounds, effPerChunk, config.skipCritic)}
        description={
          <Space direction="vertical" size={0}>
            <Text type="secondary" style={{ fontSize: 12 }}>
              {HINTS.resume}
            </Text>
            <Text type="secondary" style={{ fontSize: 12 }}>
              {HINTS.maxChunks}
            </Text>
          </Space>
        }
      />

      <ChunkPreviewDrawer open={previewOpen} onClose={() => setPreviewOpen(false)} />
    </Card>
  );
};

export default PipelineConfigCard;
