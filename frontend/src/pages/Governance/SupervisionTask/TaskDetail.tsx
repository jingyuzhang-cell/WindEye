import { App, Button, Descriptions, Divider, Drawer, Empty, Form, Input, Radio, Space, Table, Tag, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { PartitionOutlined } from '@ant-design/icons';
import { history } from '@umijs/max';
import React, { useEffect, useState } from 'react';
import {
  taskApi,
  type SupervisionResultItem,
  type SupervisionTaskItem,
} from '@/api/governanceTask';

const { Paragraph } = Typography;
const { TextArea } = Input;

const STATUS_META: Record<string, { color: string; label: string }> = {
  pending: { color: 'orange', label: '待处理' },
  running: { color: 'blue', label: '执行中' },
  completed: { color: 'green', label: '已完成' },
  cancelled: { color: 'default', label: '已取消' },
};

const CHECK_RESULT_LABELS: Record<string, string> = {
  pass: '正常',
  warning: '警告',
  violation: '违规',
};

const RISK_CHANGE_LABELS: Record<string, string> = {
  increase: '提高',
  stable: '保持',
  decrease: '降低',
};

interface TaskDetailProps {
  open: boolean;
  task: SupervisionTaskItem | null;
  onClose: () => void;
  /** 提交成功后回调（刷新列表/统计） */
  onSubmitted?: () => void;
}

const TaskDetail: React.FC<TaskDetailProps> = ({ open, task, onClose, onSubmitted }) => {
  const { message } = App.useApp();
  const [loading, setLoading] = useState(false);
  const [detail, setDetail] = useState<SupervisionTaskItem & { results: SupervisionResultItem[] } | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [form] = Form.useForm();

  useEffect(() => {
    if (open && task) {
      setLoading(true);
      setDetail(null);
      taskApi
        .detail(task.id)
        .then((resp) => {
          setDetail(resp);
          form.setFieldsValue({ check_result: 'pass', risk_change: 'stable' });
        })
        .catch(() => message.error('加载任务详情失败'))
        .finally(() => setLoading(false));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, task]);

  const handleSubmit = async () => {
    if (!task) return;
    const values = await form.validateFields().catch(() => null);
    if (!values) return;
    setSubmitting(true);
    try {
      const resp = await taskApi.submitResult(task.id, {
        check_result: values.check_result,
        risk_change: values.risk_change,
        description: values.description || null,
        attachment: values.attachment || null,
      });
      message.success(
        resp.risk_updated
          ? `检查结果已提交，风险等级 ${resp.risk_before} → ${resp.risk_after}`
          : '检查结果已提交',
      );
      onClose();
      onSubmitted?.();
    } catch (err: any) {
      const detailMsg = err?.data?.detail || err?.message;
      message.error(`提交失败：${detailMsg || err}`);
    } finally {
      setSubmitting(false);
    }
  };

  const resultColumns: ColumnsType<SupervisionResultItem> = [
    {
      title: '检查结果',
      dataIndex: 'check_result',
      width: 90,
      render: (v: string) => (
        <Tag color={v === 'violation' ? 'red' : v === 'warning' ? 'orange' : 'green'}>
          {CHECK_RESULT_LABELS[v] || v}
        </Tag>
      ),
    },
    {
      title: '风险变化',
      dataIndex: 'risk_change',
      width: 90,
      render: (v: string | null) => (v ? RISK_CHANGE_LABELS[v] || v : '-'),
    },
    { title: '说明', dataIndex: 'description', ellipsis: true },
    { title: '附件', dataIndex: 'attachment', width: 120, render: (v: string | null) => v || '-' },
    { title: '录入人', dataIndex: 'operator', width: 100 },
    { title: '时间', dataIndex: 'created_at', width: 170 },
  ];

  const completed = detail?.status === 'completed';

  return (
    <Drawer
      title={task ? `任务详情 · ${task.task_no}` : '任务详情'}
      width={720}
      open={open}
      onClose={onClose}
      destroyOnClose
    >
      {!task || !detail ? (
        <Empty description={loading ? '加载中…' : '暂无任务'} />
      ) : (
        <>
          <Descriptions
            column={2}
            size="small"
            bordered
            items={[
              { key: 'subj', label: '主体', children: detail.subject_name, span: 2 },
              { key: 'type', label: '任务类型', children: detail.task_type === 'white' ? '白名单检查' : '黑名单检查' },
              { key: 'lv', label: '风险等级', children: detail.risk_level ? `${detail.risk_level} 级` : '-' },
              { key: 'status', label: '状态', children: <Tag color={STATUS_META[detail.status]?.color}>{STATUS_META[detail.status]?.label || detail.status}</Tag> },
              { key: 'batch', label: '来源批次', children: detail.batch_no || '-' },
              { key: 'created', label: '创建时间', children: detail.created_at || '-' },
            ]}
          />

          <Divider orientation="left">协同监管</Divider>
          <Paragraph type="secondary">
            本任务可进入协同监管分步工作台执行「风险事件识别 → 证据子图 → 群体发现 → 风险传导 →
            治理报告」，完成后可对任务执行合规指标综合评价。
          </Paragraph>
          <Space style={{ marginBottom: 16 }}>
            <Button
              type="primary"
              icon={<PartitionOutlined />}
              onClick={() => history.push(`/governance/collaborative-supervision?taskId=${detail.id}`)}
            >
              进入协同监管
            </Button>
          </Space>

          <Divider orientation="left">风险来源</Divider>
          <Paragraph type="secondary">
            该任务由抽样批次「{detail.batch_no || detail.batch_id || '-'}」生成，主体经风险事件识别 →
            证据子图 → 群体发现 → 风险传导 → 治理报告后进入监管名单，并经抽样产生本次检查任务。
          </Paragraph>

          <Divider orientation="left">检查结果</Divider>
          <Table<SupervisionResultItem>
            rowKey="id"
            size="small"
            pagination={false}
            columns={resultColumns}
            dataSource={detail.results || []}
            locale={{ emptyText: '尚未提交检查结果' }}
          />

          {!completed ? (
            <>
              <Divider orientation="left">提交检查结果</Divider>
              <Form form={form} labelCol={{ span: 4 }} wrapperCol={{ span: 18 }}>
                <Form.Item label="检查结果" name="check_result" rules={[{ required: true }]}>
                  <Radio.Group>
                    <Radio.Button value="pass">○ 正常</Radio.Button>
                    <Radio.Button value="warning">○ 警告</Radio.Button>
                    <Radio.Button value="violation">○ 违规</Radio.Button>
                  </Radio.Group>
                </Form.Item>
                <Form.Item label="风险变化" name="risk_change" rules={[{ required: true }]}>
                  <Radio.Group>
                    <Radio.Button value="increase">↑ 提高</Radio.Button>
                    <Radio.Button value="stable">→ 保持</Radio.Button>
                    <Radio.Button value="decrease">↓ 降低</Radio.Button>
                  </Radio.Group>
                </Form.Item>
                <Form.Item label="说明" name="description">
                  <TextArea rows={3} maxLength={1000} showCount placeholder="检查情况说明" />
                </Form.Item>
                <Form.Item label="附件路径" name="attachment" tooltip="附件上传由文件服务提供，当前录入文件路径">
                  <Input placeholder="附件文件名/路径（可选）" />
                </Form.Item>
                <Form.Item wrapperCol={{ offset: 4, span: 18 }}>
                  <Space>
                    <Button type="primary" loading={submitting} onClick={handleSubmit}>
                      提交
                    </Button>
                    <Button onClick={onClose}>取消</Button>
                  </Space>
                </Form.Item>
              </Form>
            </>
          ) : null}
        </>
      )}
    </Drawer>
  );
};

export default TaskDetail;
