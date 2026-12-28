/**
 * ImageInput — 图像上传（视觉模态）
 * ==================================
 *
 * 用 antd `Upload.Dragger`：
 *   · 自带拖拽高亮与键盘可达性
 *   · maxCount=1 自动替换
 *   · beforeUpload 返回 false = 「只收文件不自动上传」，由调用方交给 FormData
 *
 * 预览用外部传进来的 objectURL（由页面统一管理生命周期，避免重复创建/泄漏）。
 */

import { FileImageOutlined } from '@ant-design/icons';
import type { UploadFile, UploadProps } from 'antd';
import { Button, Image, Typography, Upload } from 'antd';
import React from 'react';

import { IMAGE_ACCEPT, MAX_UPLOAD_MB, formatBytes } from '../constants';

const { Text } = Typography;
const { Dragger } = Upload;

interface Props {
  file: File | null;
  previewUrl: string;
  onChange: (f: File | null) => void;
  disabled?: boolean;
}

/** 扩展名兜底 —— 某些系统给 .webp 的 MIME 为空 */
const EXT_RE = /\.(jpg|jpeg|png|bmp|webp)$/i;

const ImageInput: React.FC<Props> = ({ file, previewUrl, onChange, disabled }) => {
  const [meta, setMeta] = React.useState<{ w: number; h: number } | null>(null);

  React.useEffect(() => {
    setMeta(null);
  }, [previewUrl]);

  const fileList: UploadFile[] = React.useMemo(
    () => (file ? [{ uid: `img-${file.name}-${file.size}`, name: file.name, status: 'done' as const }] : []),
    [file],
  );

  const beforeUpload: UploadProps['beforeUpload'] = (f) => {
    if (f.size > MAX_UPLOAD_MB * 1024 * 1024) return Upload.LIST_IGNORE;
    if (!(f.type.startsWith('image/') || EXT_RE.test(f.name))) return Upload.LIST_IGNORE;
    onChange(f as unknown as File);
    // 关键：阻止 antd 自动上传
    return false;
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
          图像{' '}
          <Text type="secondary" style={{ fontWeight: 400, fontSize: 12 }}>
            (视觉模态)
          </Text>
        </Text>
        {file ? (
          <Text type="secondary" style={{ fontSize: 12 }}>
            {formatBytes(file.size)}
            {meta ? ` · ${meta.w}×${meta.h}` : ''}
          </Text>
        ) : null}
      </div>

      <Dragger
        accept={IMAGE_ACCEPT}
        multiple={false}
        maxCount={1}
        disabled={disabled}
        fileList={fileList}
        showUploadList={false}
        beforeUpload={beforeUpload}
        style={{ padding: 0 }}
      >
        {previewUrl ? (
          <div style={{ position: 'relative', height: 200, overflow: 'hidden' }}>
            <Image
              src={previewUrl}
              alt="图像预览"
              preview={{ mask: '预览' }}
              style={{ maxHeight: 200, maxWidth: '100%', objectFit: 'contain' }}
              onLoad={(e) => {
                const img = e.currentTarget;
                setMeta({ w: img.naturalWidth, h: img.naturalHeight });
              }}
            />
            <div
              style={{
                position: 'absolute',
                left: 0,
                right: 0,
                bottom: 0,
                background: 'rgba(0,0,0,.55)',
                color: '#fff',
                fontSize: 12,
                padding: '2px 8px',
                display: 'flex',
                justifyContent: 'space-between',
              }}
            >
              <span
                style={{
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                  maxWidth: '70%',
                }}
              >
                {file?.name}
              </span>
              <span>{file ? formatBytes(file.size) : ''}</span>
            </div>
          </div>
        ) : (
          <div style={{ padding: '28px 12px' }}>
            <p className="ant-upload-drag-icon" style={{ marginBottom: 8 }}>
              <FileImageOutlined
                style={{ fontSize: 34, color: 'var(--ant-color-text-quaternary)' }}
              />
            </p>
            <p className="ant-upload-text" style={{ fontSize: 13 }}>
              拖拽图像到此处，或点击选择文件
            </p>
            <p className="ant-upload-hint" style={{ fontSize: 12 }}>
              支持 JPG / PNG / BMP / WEBP，单文件 ≤ {MAX_UPLOAD_MB} MB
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

export default ImageInput;
