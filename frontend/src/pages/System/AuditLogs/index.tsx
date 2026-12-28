import { PageContainer, type ProColumns, ProTable } from '@ant-design/pro-components';
import { Tag } from 'antd';
import React from 'react';
import { systemApi } from '@/services/system';

type AuditLogsProps = {
  embedded?: boolean;
};

export default function AuditLogs({ embedded = false }: AuditLogsProps) {
  const columns: ProColumns<any>[] = [
    { title: '时间', dataIndex: 'createdAt', valueType: 'dateTime', search: false },
    { title: '用户', dataIndex: 'username', search: false },
    {
      title: '操作类型',
      dataIndex: 'operationType',
      valueType: 'select',
      valueEnum: {
        CRAWL_COMPLETE: { text: '爬虫采集完成' },
        CRAWL_FAILED: { text: '爬虫采集失败' },
        FILE_UPLOAD: { text: '批量文件上传' },
        FILE_UPLOAD_FAILED: { text: '批量文件上传失败' },
        REGULATION_UPLOAD: { text: '法规文件上传' },
        REGULATION_UPLOAD_FAILED: { text: '法规文件上传失败' },
        LOGIN: { text: '登录' },
        LOGIN_FAILED: { text: '登录失败' },
        GRAPH_QUERY: { text: '图谱查询' },
        GRAPH_QUERY_FAILED: { text: '图谱查询失败' },
        GOVERNANCE_EXECUTE: { text: '协同治理' },
        GOVERNANCE_FAILED: { text: '协同治理失败' },
        CREATE_USER: { text: '创建用户' },
        UPDATE_USER: { text: '修改用户' },
        DELETE_USER: { text: '删除用户' },
        CREATE_ROLE: { text: '创建角色' },
        UPDATE_ROLE: { text: '修改角色' },
        DELETE_ROLE: { text: '删除角色' },
        PERMISSION_CHANGE: { text: '权限变更' },
        UPDATE_CONFIG: { text: '修改配置' },
        RISK_ANALYSIS: { text: '风险分析' },
        RISK_ANALYSIS_FAILED: { text: '风险分析失败' },
        COMMUNITY_DISCOVERY: { text: '群体发现' },
        COMPLIANCE_REPORT: { text: '合规报告' },
        REPORT_EXPORT: { text: '报告导出' },
        DATA_IMPORT: { text: '数据导入' },
        API_CALL: { text: 'API调用' },
      },
    },
    { title: '操作名称', dataIndex: 'operationName', search: false },
    { title: '资源', dataIndex: 'resourceType', search: false },
    {
      title: '文件数量',
      dataIndex: 'fileCount',
      search: false,
      render: (_, row) => row.afterData?.fileCount ?? '-',
    },
    {
      title: '结果',
      dataIndex: 'result',
      valueType: 'select',
      valueEnum: { SUCCESS: { text: '成功' }, FAILURE: { text: '失败' } },
      render: (_, row) => <Tag color={row.result === 'SUCCESS' ? 'success' : 'error'}>{row.result}</Tag>,
    },
    { title: 'Trace ID', dataIndex: 'traceId', copyable: true, search: false },
  ];
  const content = (
      <ProTable
        rowKey="id"
        columns={columns}
        options={false}
        search={{ labelWidth: 64, span: 8, defaultCollapsed: false }}
        pagination={{
          defaultPageSize: 10,
          pageSizeOptions: [10, 20, 50],
          showSizeChanger: true,
        }}
        request={async (params) => {
          const res = await systemApi.auditLogs({
            page: params.current,
            pageSize: params.pageSize,
            operationType: params.operationType,
            result: params.result,
            traceId: params.traceId,
          });
          return { data: res.data, total: res.total, success: res.success };
        }}
      />
  );

  if (embedded) {
    return content;
  }

  return <PageContainer title="操作日志">{content}</PageContainer>;
}
