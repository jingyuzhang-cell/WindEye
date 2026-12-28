/**
 * 源文件表卡片 — GET /{domain}/files 列表 + 单删 / 清空 / 刷新
 *
 * 递归展示域目录下全部文件（含爬虫生成的子目录与 CSV 索引），
 * relPath 相对域根目录；删除需 confirmed=true（后端约束）。
 */

import { ClearOutlined, DeleteOutlined, ReloadOutlined } from '@ant-design/icons';
import { App, Alert, Button, Card, Empty, Popconfirm, Space, Table, Tag, Tooltip, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import dayjs from 'dayjs';
import React from 'react';

import * as api from '../service';
import { useDatasetCollectionStore } from '../store';
import type { DatasetDomainKey, DatasetFileItem } from '../types';

const { Text } = Typography;

interface Props {
  domain: DatasetDomainKey;
}

const SourceFileTable: React.FC<Props> = ({ domain }) => {
  const { message } = App.useApp();
  const fileListState = useDatasetCollectionStore((s) => s.fileLists[domain]);
  const refreshFileList = useDatasetCollectionStore((s) => s.refreshFileList);
  const [deleting, setDeleting] = React.useState<string | null>(null);
  const [clearing, setClearing] = React.useState(false);

  const data = fileListState?.data;
  const files = data?.files ?? [];

  const handleDelete = async (record: DatasetFileItem) => {
    setDeleting(record.relPath);
    try {
      await api.deleteDomainFile(domain, record.relPath);
      message.success(`已删除 ${record.name}`);
      await refreshFileList(domain);
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setDeleting(null);
    }
  };

  const handleClear = async () => {
    setClearing(true);
    try {
      await api.clearDomainFiles(domain);
      message.success('已清空该域全部源文件');
      await refreshFileList(domain);
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setClearing(false);
    }
  };

  const columns: ColumnsType<DatasetFileItem> = [
    {
      title: '文件名',
      dataIndex: 'name',
      key: 'name',
      ellipsis: { showTitle: false },
      render: (name: string) => (
        <Tooltip placement="topLeft" title={name}>
          <Text style={{ fontSize: 13 }}>{name}</Text>
        </Tooltip>
      ),
    },
    {
      title: '相对路径',
      dataIndex: 'relPath',
      key: 'relPath',
      width: 240,
      ellipsis: { showTitle: false },
      render: (relPath: string) => (
        <Tooltip placement="topLeft" title={relPath}>
          <Text type="secondary" style={{ fontSize: 12 }}>
            {relPath}
          </Text>
        </Tooltip>
      ),
    },
    {
      title: '类型',
      dataIndex: 'suffix',
      key: 'suffix',
      width: 70,
      render: (suffix: string) => <Tag style={{ marginRight: 0 }}>{suffix || '—'}</Tag>,
    },
    {
      title: '大小',
      dataIndex: 'sizeDisplay',
      key: 'sizeDisplay',
      width: 90,
      render: (v: string) => <Text style={{ fontSize: 12 }}>{v}</Text>,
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
    {
      title: '操作',
      key: 'action',
      width: 80,
      render: (_, record) => (
        <Popconfirm
          title="删除该文件？"
          description="删除后不可恢复"
          okText="删除"
          okButtonProps={{ danger: true }}
          onConfirm={() => void handleDelete(record)}
        >
          <Button
            type="link"
            size="small"
            danger
            icon={<DeleteOutlined />}
            loading={deleting === record.relPath}
          >
            删除
          </Button>
        </Popconfirm>
      ),
    },
  ];

  return (
    <Card
      title="源文件列表"
      size="small"
      extra={
        <Space>
          <Text type="secondary" style={{ fontSize: 12 }}>
            {data ? `${data.stats.fileCount} 个文件 · ${data.stats.totalSizeDisplay}` : ''}
          </Text>
          <Button
            size="small"
            icon={<ReloadOutlined />}
            onClick={() => void refreshFileList(domain)}
            loading={fileListState?.loading}
          >
            刷新
          </Button>
          <Popconfirm
            title="清空该域全部源文件？"
            description="将删除该域文件夹内所有文件与子目录，不可恢复"
            okText="清空"
            okButtonProps={{ danger: true }}
            onConfirm={() => void handleClear()}
          >
            <Button size="small" danger icon={<ClearOutlined />} disabled={files.length === 0} loading={clearing}>
              清空
            </Button>
          </Popconfirm>
        </Space>
      }
    >
      {fileListState?.error && (
        <Alert type="error" showIcon style={{ marginBottom: 12 }} message={`文件列表加载失败: ${fileListState.error}`} />
      )}

      <Table<DatasetFileItem>
        rowKey="relPath"
        columns={columns}
        dataSource={files}
        loading={fileListState?.loading ?? false}
        size="small"
        locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无文件，可通过爬虫采集或手动导入" /> }}
        pagination={{
          pageSize: 10,
          showSizeChanger: false,
          hideOnSinglePage: true,
          showTotal: (total) => `共 ${total} 个文件`,
        }}
      />
    </Card>
  );
};

export default SourceFileTable;
