/**
 * AudioInput — 音频上传（听觉模态）
 * ==================================
 *
 * ⚠️ 只做文件上传，**不做浏览器录音**。
 *    浏览器 MediaRecorder 默认输出 webm/opus，后端 torchaudio / librosa
 *    对它的支持不如 mp3/wav 稳。这是实测结论，保留该约束。
 */

import { AudioOutlined, SoundOutlined } from '@ant-design/icons';
import type { UploadFile, UploadProps } from 'antd';
import { Button, Space, Typography, Upload } from 'antd';
import React from 'react';

import { AUDIO_ACCEPT, MAX_UPLOAD_MB, formatBytes } from '../constants';

const { Text } = Typography;
const { Dragger } = Upload;

interface Props {
  file: File | null;
  audioUrl: string;
  onChange: (f: File | null) => void;
  disabled?: boolean;
}

/** 扩展名兜底 —— 有些系统给 .wav 的 MIME 是空字符串 */
const EXT_RE = /\.(mp3|wav|flac|m4a|ogg|aac)$/i;

const AudioInput: React.FC<Props> = ({ file, audioUrl, onChange, disabled }) => {
  const fileList: UploadFile[] = React.useMemo(
    () => (file ? [{ uid: `aud-${file.name}-${file.size}`, name: file.name, status: 'done' as const }] : []),
    [file],
  );

  const beforeUpload: UploadProps['beforeUpload'] = (f) => {
    if (f.size > MAX_UPLOAD_MB * 1024 * 1024) return Upload.LIST_IGNORE;
    const ok = f.type.startsWith('audio/') || EXT_RE.test(f.name);
    if (!ok) return Upload.LIST_IGNORE;
    onChange(f as unknown as File);
    return false; // 不自动上传
  };

  return (
    <div>
      <div
        style={{
          display: 'flex',
          alignItems: 'baseline',
          justifyContent: 'space-between',
          marginBottom: 6,
        }}
      >
        <Text strong style={{ fontSize: 13 }}>
          音频{' '}
          <Text type="secondary" style={{ fontWeight: 400, fontSize: 12 }}>
            (听觉模态)
          </Text>
        </Text>
        {file ? (
          <Text type="secondary" style={{ fontSize: 12 }}>
            {formatBytes(file.size)}
          </Text>
        ) : null}
      </div>

      <Dragger
        accept={AUDIO_ACCEPT}
        multiple={false}
        maxCount={1}
        disabled={disabled}
        fileList={fileList}
        showUploadList={false}
        beforeUpload={beforeUpload}
      >
        {audioUrl ? (
          <div style={{ padding: '12px 16px', textAlign: 'left' }}>
            <Space size={8} style={{ marginBottom: 8, width: '100%' }}>
              <SoundOutlined />
              <Text style={{ fontSize: 12 }} ellipsis={{ tooltip: file?.name }}>
                {file?.name}
              </Text>
              <Text type="secondary" style={{ fontSize: 12 }}>
                {file ? formatBytes(file.size) : ''}
              </Text>
            </Space>
            {/* eslint-disable-next-line jsx-a11y/media-has-caption */}
            <audio controls src={audioUrl} style={{ width: '100%', height: 36 }} />
          </div>
        ) : (
          <div style={{ padding: '28px 12px' }}>
            <p className="ant-upload-drag-icon" style={{ marginBottom: 8 }}>
              <AudioOutlined
                style={{ fontSize: 34, color: 'var(--ant-color-text-quaternary)' }}
              />
            </p>
            <p className="ant-upload-text" style={{ fontSize: 13 }}>
              拖拽音频到此处，或点击选择文件
            </p>
            <p className="ant-upload-hint" style={{ fontSize: 12 }}>
              支持 MP3 / WAV / FLAC / M4A，单文件 ≤ {MAX_UPLOAD_MB} MB
            </p>
          </div>
        )}
      </Dragger>

      <Button
        size="small"
        type="text"
        disabled={disabled || !file}
        onClick={() => onChange(null)}
        style={{ marginTop: 8 }}
      >
        清除
      </Button>
    </div>
  );
};

export default AudioInput;
