import { PageContainer } from '@ant-design/pro-components';
import {
  UserOutlined,
} from '@ant-design/icons';
import {
  Card,
  Col,
  Row,
  Space,
  Statistic,
  Table,
  Tabs,
  Tag,
  Typography,
} from 'antd';
import React, { useEffect, useState } from 'react';
import { systemApi } from '@/services/system';
import ApiLogs from '../ApiLogs';
import AuditLogs from '../AuditLogs';
// 用户管理 tab 暂隐藏；恢复时取消注释：
// import SystemUsers from '../Users';

const { Text } = Typography;

const ServiceState: React.FC<{ name: string; value?: any }> = ({ name, value }) => {
  const up = value?.status === 'up';
  return (
    <Space style={{ width: '100%', justifyContent: 'space-between' }}>
      <Text>{name}</Text>
      <Tag color={up ? 'success' : value?.status === 'disabled' ? 'default' : 'error'}>
        {up ? `正常 ${value?.latencyMs ?? 0}ms` : value?.status === 'disabled' ? '未启用' : '不可用'}
      </Tag>
    </Space>
  );
};

export default function SystemAdmin() {
  const [dashboard, setDashboard] = useState<any>({});
  const [health, setHealth] = useState<any>({});
  const [auditPreview, setAuditPreview] = useState<any[]>([]);
  const [apiErrorPreview, setApiErrorPreview] = useState<any[]>([]);

  useEffect(() => {
    void Promise.all([
      systemApi.dashboard(),
      systemApi.health(),
      systemApi.auditLogs({ page: 1, pageSize: 50 }),
      systemApi.apiLogs({ page: 1, pageSize: 50, success: false }),
    ]).then(([d, h, audit, apiErrors]) => {
      setDashboard(d.data ?? {});
      setHealth(h.data?.services ?? {});
      // 只保留近两天的记录
      const twoDaysAgo = new Date(Date.now() - 2 * 24 * 60 * 60 * 1000).toISOString()
      setAuditPreview((audit.data ?? []).filter((item: any) => item.createdAt >= twoDaysAgo));
      setApiErrorPreview((apiErrors.data ?? []).filter((item: any) => item.createdAt >= twoDaysAgo));
    });
  }, []);

  const stats = [
    ['用户总数', dashboard.users?.total ?? 0, <UserOutlined key="user" />],
  ] as const;

  const overviewTab = (
    <>
      <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
        {stats.map(([title, value, icon]) => (
          <Col xs={24} sm={12} key={title}>
            <Card size="small" style={{ height: '100%' }}>
              <Statistic title={title} value={value} prefix={icon} />
            </Card>
          </Col>
        ))}
        <Col xs={24} sm={12}>
          <Card title="服务状态" size="small" style={{ height: '100%' }}>
            <Space direction="vertical" style={{ width: '100%' }}>
              <ServiceState name="Neo4j" value={health.neo4j} />
              <ServiceState name="MySQL" value={health.mysql} />
            </Space>
          </Card>
        </Col>
      </Row>
      <Row gutter={[16, 16]}>
        <Col xs={24} lg={12}>
          <Card title="最近操作日志" size="small" style={{ height: '100%' }}>
            <Table
              size="small"
              rowKey="id"
              pagination={false}
              scroll={{ y: 'calc(100vh - 360px)', x: 'max-content' }}
              dataSource={auditPreview}
              columns={[
                { title: '用户', dataIndex: 'username', width: 100 },
                { title: '操作', dataIndex: 'operationName', ellipsis: true },
                {
                  title: '结果',
                  dataIndex: 'result',
                  width: 80,
                  render: (value) => (
                    <Tag color={value === 'SUCCESS' ? 'success' : 'error'}>{value}</Tag>
                  ),
                },
              ]}
            />
          </Card>
        </Col>
        <Col xs={24} lg={12}>
          <Card title="最近异常 API" size="small" style={{ height: '100%' }}>
            <Table
              size="small"
              rowKey="id"
              pagination={false}
              scroll={{ y: 'calc(100vh - 360px)', x: 'max-content' }}
              dataSource={apiErrorPreview}
              columns={[
                { title: '时间', dataIndex: 'createdAt', width: 160 },
                { title: '方法', dataIndex: 'method', width: 80 },
                { title: '路径', dataIndex: 'path', ellipsis: true },
                {
                  title: '状态码',
                  dataIndex: 'statusCode',
                  width: 80,
                  render: (value) => <Tag color="error">{value}</Tag>,
                },
              ]}
            />
          </Card>
        </Col>
      </Row>
    </>
  );

  return (
    <PageContainer
      title="系统管理"
      content="统一的系统管理工作台，集中查看系统运行状态、用户管理、日志与开放 API 监控。"
    >
      <Card style={{ marginTop: 0 }}>
        <Tabs
          defaultActiveKey="overview"
          items={[
            { key: 'overview', label: '总览', children: overviewTab },
            // 用户管理 tab 暂隐藏（后续按需恢复）：
            // { key: 'users', label: '用户管理', children: <SystemUsers embedded /> },
            { key: 'audit', label: '操作日志', children: <AuditLogs embedded /> },
            { key: 'api', label: '开放 API 监控', children: <ApiLogs embedded /> },
          ]}
        />
      </Card>
    </PageContainer>
  );
}
