/**
 * PresetBar — 快速测试预设
 * ========================
 *
 * 预设样本来自测试集（默认 test_data/），由后端 /presets 列出。
 * 点击后：并行拉取该预设**实际拥有**的模态（纯图 / 纯音 / 图+音）
 * → 包成 File → 交给页面写入输入区。缺失的模态以 null 传递。
 *
 * ⚠️ 集成后关键变化：
 *   旧版是 `/testdata/<file>`（推理 API 直连，路径拼接出过 bug）。
 *   现在统一走 `/api/v1/poisoning/testdata/<file>`，由大项目后端转发，
 *   且 URL 由**服务端**拼好（preset.imageUrl / preset.audioUrl），
 *   前端不再自己拼路径 —— 这正是之前路径写错的根因修复。
 */

import { ThunderboltOutlined } from '@ant-design/icons';
import { ProCard } from '@ant-design/pro-components';
import { Alert, Button, Space, Typography } from 'antd';
import React from 'react';

import { fetchPresets } from '../service';
import type { PresetItem } from '../types';

const { Text } = Typography;

interface Props {
  disabled?: boolean;
  /** 选中后回调：文本 + 已下载好的模态文件（该预设没有的模态为 null） */
  onPick: (preset: PresetItem, files: { image: File | null; audio: File | null }) => void;
}

/** 单批拉取超时（走大项目后端转发，本地网络为主） */
const FETCH_TIMEOUT_MS = 30_000;

/**
 * 拉取单个模态的样本文件；**该模态不存在时返回 null，不发任何请求**。
 *
 * ⚠️ 这里的空值判断是必须的，不是防御性编程：
 * 14 个预设里有一半是单模态（纯图 / 纯音），后端会把缺失的那个模态
 * 拼成**空串**（`_to_testdata_url(None) === ""`）。
 * 若照常 `fetch("")`，浏览器会把空串解析成**当前页面地址**，
 * umi dev 的 SPA 兜底返回 index.html（200 OK，`text/html`），
 * 于是这段 HTML 字节被当成图片/音频塞进 FormData →
 * 推理侧 PIL 直接报 `cannot identify image file <_io.BytesIO object>`。
 */
async function downloadAsFile(
  url: string,
  fallbackName: string,
  fallbackMime: string,
): Promise<File | null> {
  if (!url || !url.trim()) return null;

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  try {
    const res = await fetch(url, { signal: controller.signal });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    const blob = await res.blob();
    const name = url.split('/').pop() || fallbackName;
    return new File([blob], name, { type: blob.type || fallbackMime });
  } finally {
    clearTimeout(timer);
  }
}

const PresetBar: React.FC<Props> = ({ disabled, onPick }) => {
  const [presets, setPresets] = React.useState<PresetItem[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [busy, setBusy] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    let alive = true;
    void (async () => {
      try {
        const list = await fetchPresets();
        if (alive) setPresets(list);
      } catch (err) {
        if (alive) {
          setError(err instanceof Error ? err.message : String(err));
        }
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  const apply = React.useCallback(
    async (preset: PresetItem) => {
      setBusy(preset.label);
      setError(null);
      try {
        const [image, audio] = await Promise.all([
          downloadAsFile(preset.imageUrl, preset.imageName || 'preset.jpg', 'image/jpeg'),
          downloadAsFile(preset.audioUrl, preset.audioName || 'preset.wav', 'audio/wav'),
        ]);
        if (!image && !audio) {
          throw new Error('该预设未提供任何模态文件');
        }
        onPick(preset, { image, audio });
      } catch (err) {
        setError(
          `${preset.label}：预设文件拉取失败 — ${err instanceof Error ? err.message : String(err)}`,
        );
      } finally {
        setBusy(null);
      }
    },
    [onPick],
  );

  return (
    <ProCard
      bordered
      size="small"
      title={
        <Space size={8}>
          <ThunderboltOutlined />
          <span style={{ fontSize: 13 }}>快速测试预设</span>
          <Text type="secondary" style={{ fontWeight: 400, fontSize: 12 }}>
            点击自动填充图像 + 音频 + 文本
          </Text>
        </Space>
      }
      loading={loading}
    >
      {error ? (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 12, fontSize: 12 }}
          message={error}
        />
      ) : null}

      {!loading && presets.length === 0 && !error ? (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12, fontSize: 12 }}
          message="未获取到预设样本"
          description={
            <>
              请确认推理服务侧存在测试集目录，且大项目后端已正确挂载{' '}
              <Text code>/api/v1/poisoning/presets</Text>。也可直接手动上传图像与音频。
            </>
          }
        />
      ) : null}

      <Space size={8} wrap>
        {presets.map((preset) => (
          <Button
            key={preset.label}
            size="small"
            loading={busy === preset.label}
            disabled={disabled || (busy !== null && busy !== preset.label)}
            onClick={() => void apply(preset)}
          >
            {preset.label}
          </Button>
        ))}
      </Space>
    </ProCard>
  );
};

export default PresetBar;
