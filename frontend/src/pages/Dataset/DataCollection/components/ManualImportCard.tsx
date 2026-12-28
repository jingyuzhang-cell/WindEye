/**
 * 手动导入卡片 — Upload.Dragger 多文件选择 + 手动 FormData 上传
 *
 * beforeUpload 返回 false 阻止自动上传；点击"开始导入"统一 POST
 * /{domain}/uploads（追加语义，后端负责后缀白名单/魔数校验/时间戳改名/SHA256）。
 */

import { InboxOutlined, UploadOutlined } from '@ant-design/icons';
import { App, Button, Card, Space, Tag, Upload } from 'antd';
import type { UploadFile } from 'antd';
import React from 'react';

import * as api from '../service';
import { useDatasetCollectionStore } from '../store';
import type { DatasetDomainKey } from '../types';

interface Props {
  domain: DatasetDomainKey;
  domainLabel: string;
  allowedSuffixes: string[];
}

const ManualImportCard: React.FC<Props> = ({ domain, domainLabel, allowedSuffixes }) => {
  const { message } = App.useApp();
  const refreshFileList = useDatasetCollectionStore((s) => s.refreshFileList);
  const [fileList, setFileList] = React.useState<UploadFile[]>([]);
  const [uploading, setUploading] = React.useState(false);

  const handleUpload = async () => {
    const files = fileList.map((f) => f.originFileObj).filter((f): f is NonNullable<typeof f> => !!f);
    if (files.length === 0) return;

    setUploading(true);
    try {
      const result = await api.uploadFiles(domain, files);
      if (result.count > 0) {
        message.success(`成功导入 ${result.count} 个文件到「${domainLabel}」源文件夹`);
      }
      if (result.rejected.length > 0) {
        message.warning({
          content: `被拒绝 ${result.rejected.length} 个：${result.rejected.map((r) => `${r.name}（${r.reason}）`).join('；')}`,
          duration: 6,
        });
      }
      if (result.count === 0 && result.rejected.length === 0) {
        message.info('未导入任何文件');
      }
      if (result.count > 0) {
        setFileList([]);
        void refreshFileList(domain);
      }
    } catch (err) {
      message.error({
        content: `上传失败: ${err instanceof Error ? err.message : String(err)}`,
        duration: 6,
      });
    } finally {
      setUploading(false);
    }
  };

  return (
    <Card title="手动导入文件" size="small">
      <Upload.Dragger
        multiple
        accept={allowedSuffixes.length ? allowedSuffixes.join(',') : undefined}
        fileList={fileList}
        beforeUpload={() => false}
        onChange={({ fileList: fl }) => setFileList(fl)}
        onDrop={() => undefined}
        itemRender={(originNode, file) => (
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '2px 0' }}>
            {originNode}
            {file.size != null && (
              <Tag style={{ marginRight: 0 }}>{(file.size / 1024).toFixed(1)} KB</Tag>
            )}
          </div>
        )}
      >
        <p className="ant-upload-drag-icon">
          <InboxOutlined />
        </p>
        <p className="ant-upload-text">点击或拖拽文件到此处</p>
        <p className="ant-upload-hint">
          支持格式：{allowedSuffixes.join(' / ')}；单文件 ≤ 50MB；导入为追加式，不覆盖已有文件
        </p>
      </Upload.Dragger>

      <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 12 }}>
        <Space>
          <Button onClick={() => setFileList([])} disabled={fileList.length === 0 || uploading}>
            清空选择
          </Button>
          <Button
            type="primary"
            icon={<UploadOutlined />}
            onClick={() => void handleUpload()}
            loading={uploading}
            disabled={fileList.length === 0}
          >
            开始导入（{fileList.length}）
          </Button>
        </Space>
      </div>
    </Card>
  );
};

export default ManualImportCard;
