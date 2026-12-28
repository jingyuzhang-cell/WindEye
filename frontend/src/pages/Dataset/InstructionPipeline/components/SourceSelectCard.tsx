/**
 * 语料选择卡片 — 域 Tab + dataset_sources 文件多选 + Dragger 直传 + 已选清单
 *
 * 四域 Tab 各自列出 dataset_sources/{domain} 下文件（Table rowSelection 跨页保持），
 * 上传复用 /sources/{domain}/upload 落同一域目录；已选清单跨域汇总、可逐项移除。
 */

import { InboxOutlined, UploadOutlined } from '@ant-design/icons';
import { App, Button, Card, Empty, Space, Table, Tabs, Tag, Typography, Upload } from 'antd';
import type { UploadFile } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import dayjs from 'dayjs';
import React, { useEffect, useState } from 'react';

import { DOMAIN_LABELS, DOMAIN_ORDER } from '../constants';
import * as api from '../service';
import { useInstructionPipelineStore } from '../store';
import type { InstructionDomainKey, SourceFileItem } from '../types';

const { Text } = Typography;

const DomainFilePanel: React.FC<{ domain: InstructionDomainKey }> = ({ domain }) => {
  const { message } = App.useApp();
  const fileListState = useInstructionPipelineStore((s) => s.fileLists[domain]);
  const refreshFileList = useInstructionPipelineStore((s) => s.refreshFileList);
  const selectedFiles = useInstructionPipelineStore((s) => s.selectedFiles);
  const toggleFile = useInstructionPipelineStore((s) => s.toggleFile);
  const [uploadList, setUploadList] = useState<UploadFile[]>([]);
  const [uploading, setUploading] = useState(false);

  useEffect(() => {
    if (!fileListState?.data) {
      void refreshFileList(domain);
    }
  }, [domain, fileListState?.data, refreshFileList]);

  const files = fileListState?.data?.files ?? [];
  const selectedKeys = selectedFiles.filter((f) => f.domain === domain).map((f) => f.relPath);

  const handleUpload = async () => {
    const raw = uploadList.map((f) => f.originFileObj).filter((f): f is NonNullable<typeof f> => !!f);
    if (raw.length === 0) return;
    setUploading(true);
    try {
      const result = await api.uploadSources(domain, raw);
      if (result.count > 0) {
        message.success(`成功导入 ${result.count} 个语料文件到「${DOMAIN_LABELS[domain]}」`);
        setUploadList([]);
        await refreshFileList(domain);
      }
      if (result.rejected.length > 0) {
        message.warning({
          content: `被拒绝 ${result.rejected.length} 个：${result.rejected.map((r) => `${r.name}（${r.reason}）`).join('；')}`,
          duration: 6,
        });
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

  const columns: ColumnsType<SourceFileItem> = [
    {
      title: '文件名',
      dataIndex: 'name',
      key: 'name',
      ellipsis: { showTitle: false },
      render: (name: string) => <Text style={{ fontSize: 13 }}>{name}</Text>,
    },
    {
      title: '大小',
      dataIndex: 'sizeDisplay',
      key: 'sizeDisplay',
      width: 90,
      render: (v: string) => (
        <Text type="secondary" style={{ fontSize: 12 }}>
          {v}
        </Text>
      ),
    },
    {
      title: '修改时间',
      dataIndex: 'modifiedAt',
      key: 'modifiedAt',
      width: 150,
      render: (v: string) => (
        <Text type="secondary" style={{ fontSize: 12 }}>
          {v ? dayjs(v).format('YYYY-MM-DD HH:mm') : '—'}
        </Text>
      ),
    },
  ];

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Upload.Dragger
        multiple
        accept=".pdf,.txt,.md,.docx"
        fileList={uploadList}
        beforeUpload={() => false}
        onChange={({ fileList: fl }) => setUploadList(fl)}
        onDrop={() => undefined}
      >
        <p className="ant-upload-drag-icon">
          <InboxOutlined />
        </p>
        <p className="ant-upload-text">点击或拖拽语料文件到此处（可选）</p>
        <p className="ant-upload-hint">
          支持 .pdf / .txt / .md / .docx；上传后落入「{DOMAIN_LABELS[domain]}」源文件夹，与采集页共享
        </p>
      </Upload.Dragger>
      <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
        <Space>
          <Button onClick={() => setUploadList([])} disabled={uploadList.length === 0 || uploading}>
            清空
          </Button>
          <Button
            type="primary"
            ghost
            icon={<UploadOutlined />}
            onClick={() => void handleUpload()}
            loading={uploading}
            disabled={uploadList.length === 0}
          >
            上传（{uploadList.length}）
          </Button>
        </Space>
      </div>

      <Table<SourceFileItem>
        rowKey="relPath"
        columns={columns}
        dataSource={files}
        loading={fileListState?.loading ?? false}
        size="small"
        locale={{
          emptyText: (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description="该域暂无语料，可先在「多领域数据采集」页采集，或直接上传"
            />
          ),
        }}
        pagination={{ pageSize: 8, showSizeChanger: false, hideOnSinglePage: true, showTotal: (t) => `共 ${t} 个` }}
        rowSelection={{
          selectedRowKeys: selectedKeys,
          preserveSelectedRowKeys: true,
          onChange: (keys) => {
            // 按全量 dataSource 做 key 差量同步（dataSource 未分页截断，翻页选择可保留）
            const keySet = new Set(keys as string[]);
            selectedFiles
              .filter((f) => f.domain === domain && !keySet.has(f.relPath))
              .forEach((f) => {
                toggleFile(f, false);
              });
            files
              .filter(
                (f) =>
                  keySet.has(f.relPath) &&
                  !selectedFiles.some((s) => s.domain === domain && s.relPath === f.relPath),
              )
              .forEach((f) => {
                toggleFile({ domain, relPath: f.relPath, name: f.name, sizeDisplay: f.sizeDisplay }, true);
              });
          },
        }}
      />
    </Space>
  );
};

const SourceSelectCard: React.FC = () => {
  const selectedFiles = useInstructionPipelineStore((s) => s.selectedFiles);
  const clearSelection = useInstructionPipelineStore((s) => s.clearSelection);
  const toggleFile = useInstructionPipelineStore((s) => s.toggleFile);

  return (
    <Card
      title="① 语料选择"
      size="small"
      extra={
        selectedFiles.length > 0 ? (
          <Space>
            <Text type="secondary" style={{ fontSize: 12 }}>
              已选 {selectedFiles.length} 个
            </Text>
            <Button size="small" onClick={clearSelection}>
              全部清除
            </Button>
          </Space>
        ) : null
      }
    >
      <Tabs
        defaultActiveKey="risk_event"
        items={DOMAIN_ORDER.map((key) => ({
          key,
          label: `${DOMAIN_LABELS[key]}`,
          children: <DomainFilePanel domain={key} />,
        }))}
      />

      {selectedFiles.length > 0 && (
        <div style={{ marginTop: 4, display: 'flex', flexWrap: 'wrap', gap: 4 }}>
          {selectedFiles.map((f) => (
            <Tag
              key={`${f.domain}/${f.relPath}`}
              closable
              onClose={(e) => {
                e.preventDefault();
                toggleFile(f, false);
              }}
            >
              {DOMAIN_LABELS[f.domain]} · {f.name}
            </Tag>
          ))}
        </div>
      )}
    </Card>
  );
};

export default SourceSelectCard;
