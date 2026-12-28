import { EyeOutlined, PartitionOutlined } from '@ant-design/icons';
import { Button, Input, Select, Space, Table, Tag } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { history } from '@umijs/max';
import React from 'react';
import type { SupervisionTaskItem } from '@/api/governanceTask';

const STATUS_META: Record<string, { color: string; label: string }> = {
  pending: { color: 'orange', label: '待处理' },
  running: { color: 'blue', label: '执行中' },
  completed: { color: 'green', label: '已完成' },
  cancelled: { color: 'default', label: '已取消' },
};

const LEVEL_TAGS: Record<number, { color: string; label: string }> = {
  1: { color: 'magenta', label: 'Ⅰ级' },
  2: { color: 'red', label: 'Ⅱ级' },
  3: { color: 'orange', label: 'Ⅲ级' },
  4: { color: 'gold', label: 'Ⅳ级' },
  5: { color: 'green', label: 'Ⅴ级' },
};

interface TaskListProps {
  loading: boolean;
  rows: SupervisionTaskItem[];
  total: number;
  page: number;
  pageSize: number;
  status?: string;
  riskLevel?: number;
  keyword: string;
  onStatusChange: (v: string | undefined) => void;
  onRiskLevelChange: (v: number | undefined) => void;
  onKeywordChange: (v: string) => void;
  onSearch: () => void;
  onReset: () => void;
  onPageChange: (page: number, pageSize: number) => void;
  onViewDetail: (row: SupervisionTaskItem) => void;
}

const TaskList: React.FC<TaskListProps> = ({
  loading,
  rows,
  total,
  page,
  pageSize,
  status,
  riskLevel,
  keyword,
  onStatusChange,
  onRiskLevelChange,
  onKeywordChange,
  onSearch,
  onReset,
  onPageChange,
  onViewDetail,
}) => {
  const columns: ColumnsType<SupervisionTaskItem> = [
    { title: '任务编号', dataIndex: 'task_no', width: 190 },
    { title: '主体', dataIndex: 'subject_name', width: 240, ellipsis: true },
    {
      title: '风险等级',
      dataIndex: 'risk_level',
      width: 80,
      render: (v: number | null) => {
        if (!v) return '-';
        const meta = LEVEL_TAGS[v] || { color: 'default', label: String(v) };
        return <Tag color={meta.color}>{meta.label}</Tag>;
      },
    },
    { title: '来源批次', dataIndex: 'batch_no', width: 190, ellipsis: true },
    {
      title: '状态',
      dataIndex: 'status',
      width: 80,
      render: (v: string) => {
        const meta = STATUS_META[v] || { color: 'default', label: v };
        return <Tag color={meta.color}>{meta.label}</Tag>;
      },
    },
    { title: '创建时间', dataIndex: 'created_at', width: 155 },
    {
      title: '操作',
      key: 'action',
      width: 180,
      render: (_, row) => (
        <Space size={0}>
          <Button size="small" type="link" icon={<EyeOutlined />} onClick={() => onViewDetail(row)}>
            查看详情
          </Button>
          <Button
            size="small"
            type="link"
            icon={<PartitionOutlined />}
            onClick={() => history.push(`/governance/collaborative-supervision?taskId=${row.id}`)}
          >
            进入协同监管
          </Button>
        </Space>
      ),
    },
  ];

  return (
    <div>
      <Space wrap style={{ marginBottom: 16 }}>
        <Select
          placeholder="任务状态"
          allowClear
          value={status}
          onChange={onStatusChange}
          style={{ width: 130 }}
          options={[
            { value: 'pending', label: '待处理' },
            { value: 'running', label: '执行中' },
            { value: 'completed', label: '已完成' },
            { value: 'cancelled', label: '已取消' },
          ]}
        />
        <Select
          placeholder="风险等级"
          allowClear
          value={riskLevel}
          onChange={onRiskLevelChange}
          style={{ width: 130 }}
          options={[1, 2, 3, 4, 5].map((lv) => ({
            value: lv,
            label: LEVEL_TAGS[lv].label,
          }))}
        />
        <Input
          placeholder="主体名称 / 任务编号关键词"
          allowClear
          value={keyword}
          onChange={(e) => onKeywordChange(e.target.value)}
          style={{ width: 240 }}
          onPressEnter={onSearch}
        />
        <Button type="primary" onClick={onSearch}>
          查询
        </Button>
        <Button onClick={onReset}>重置</Button>
      </Space>
      <Table<SupervisionTaskItem>
        rowKey="id"
        loading={loading}
        columns={columns}
        dataSource={rows}
        scroll={{ x: 'max-content' }}
        pagination={{
          current: page,
          pageSize,
          total,
          showSizeChanger: true,
          showTotal: (t) => `共 ${t} 条任务`,
          onChange: onPageChange,
        }}
      />
    </div>
  );
};

export default TaskList;
