import { App, Col, Row, Statistic } from 'antd';
import { PageContainer } from '@ant-design/pro-components';
import React, { useCallback, useEffect, useState } from 'react';
import { taskApi, type SupervisionTaskItem } from '@/api/governanceTask';
import TaskDetail from './TaskDetail';
import TaskList from './TaskList';

/** 监管任务管理（Phase 5）：任务列表 + 详情 + 检查结果录入 + 风险回流 */
const SupervisionTask: React.FC = () => {
  const { message } = App.useApp();
  const [loading, setLoading] = useState(false);
  const [rows, setRows] = useState<SupervisionTaskItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [status, setStatus] = useState<string | undefined>();
  const [riskLevel, setRiskLevel] = useState<number | undefined>();
  const [keyword, setKeyword] = useState('');

  const [counts, setCounts] = useState<Record<string, number>>({
    pending: 0,
    running: 0,
    completed: 0,
  });

  const [detailOpen, setDetailOpen] = useState(false);
  const [currentTask, setCurrentTask] = useState<SupervisionTaskItem | null>(null);

  const fetchCounts = useCallback(async () => {
    try {
      const [p, r, c] = await Promise.all([
        taskApi.list({ status: 'pending', page: 1, pageSize: 1 }),
        taskApi.list({ status: 'running', page: 1, pageSize: 1 }),
        taskApi.list({ status: 'completed', page: 1, pageSize: 1 }),
      ]);
      setCounts({ pending: p.total, running: r.total, completed: c.total });
    } catch {
      // 统计失败不阻塞列表
    }
  }, []);

  const fetchList = useCallback(
    async (p = page, ps = pageSize, st = status, rl = riskLevel, kw = keyword) => {
      setLoading(true);
      try {
        const params: Record<string, any> = { page: p, pageSize: ps };
        if (st) params.status = st;
        if (rl) params.risk_level = rl;
        if (kw) params.keyword = kw;
        const resp = await taskApi.list(params);
        setRows(resp.data || []);
        setTotal(resp.total || 0);
      } catch {
        message.error('加载监管任务失败');
      } finally {
        setLoading(false);
      }
    },
    [message, page, pageSize, status, riskLevel, keyword],
  );

  useEffect(() => {
    fetchList(1, pageSize);
    fetchCounts();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const refreshAll = () => {
    fetchList();
    fetchCounts();
  };

  const handleReset = () => {
    setStatus(undefined);
    setRiskLevel(undefined);
    setKeyword('');
    fetchList(1, pageSize, undefined, undefined, '');
  };

  return (
    <PageContainer title="监管任务管理">
      <Row gutter={16} style={{ marginBottom: 16 }}>
        <Col span={8}>
          <div style={{ background: '#fff', borderTop: '3px solid #faad14', borderRadius: 8, padding: '12px 16px' }}>
            <Statistic title="待处理" value={counts.pending} />
          </div>
        </Col>
        <Col span={8}>
          <div style={{ background: '#fff', borderTop: '3px solid #1677ff', borderRadius: 8, padding: '12px 16px' }}>
            <Statistic title="执行中" value={counts.running} />
          </div>
        </Col>
        <Col span={8}>
          <div style={{ background: '#fff', borderTop: '3px solid #52c41a', borderRadius: 8, padding: '12px 16px' }}>
            <Statistic title="已完成" value={counts.completed} />
          </div>
        </Col>
      </Row>
      <TaskList
        loading={loading}
        rows={rows}
        total={total}
        page={page}
        pageSize={pageSize}
        status={status}
        riskLevel={riskLevel}
        keyword={keyword}
        onStatusChange={setStatus}
        onRiskLevelChange={setRiskLevel}
        onKeywordChange={setKeyword}
        onSearch={() => fetchList(1, pageSize)}
        onReset={handleReset}
        onPageChange={(p, ps) => {
          setPage(p);
          setPageSize(ps);
          fetchList(p, ps);
        }}
        onViewDetail={(row) => {
          setCurrentTask(row);
          setDetailOpen(true);
        }}
      />
      <TaskDetail
        open={detailOpen}
        task={currentTask}
        onClose={() => setDetailOpen(false)}
        onSubmitted={refreshAll}
      />
    </PageContainer>
  );
};

export default SupervisionTask;
