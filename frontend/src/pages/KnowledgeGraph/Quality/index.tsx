import {
  CheckCircleOutlined,
  ClockCircleOutlined,
  FileTextOutlined,
  ReloadOutlined,
  SafetyCertificateOutlined,
  SaveOutlined,
} from '@ant-design/icons';
import { PageContainer } from '@ant-design/pro-components';
import {
  Alert,
  Button,
  Card,
  Col,
  Progress,
  Row,
  Spin,
  Statistic,
  Tabs,
  Tag,
  Tooltip,
  Typography,
  message,
} from 'antd';
import dayjs from 'dayjs';
import React, { useCallback, useEffect, useMemo, useState } from 'react';

import {
  getGraphQualityHistory,
  getGraphQualityOverview,
  getGraphQualityReport,
  saveGraphQualitySnapshot,
  type QualityEvaluation,
  type QualityHistory,
  type QualityReport,
} from '@/api/knowledgeGraph';

import HistoryTrend from './components/HistoryTrend';
import IndicatorSystem from './components/IndicatorSystem';
import QualityRadar from './components/QualityRadar';
import ReportPanel from './components/ReportPanel';

const { Text } = Typography;

const GRADE_COLORS: Record<string, string> = {
  优秀: '#52c41a',
  良好: '#1677ff',
  中等: '#faad14',
  及格: '#fa8c16',
  待改进: '#f5222d',
};

const SCORE_COLORS: Record<string, string> = {
  completeness: '#1677ff',
  consistency: '#722ed1',
  accuracy: '#13c2c2',
  timeliness: '#fa8c16',
};

// ══ 临时演示数据覆盖（仅前端显示，数据库不变）2026-09-22 ══
// “关系总数”按需展示指定数值；后端评价接口与图数据库真实数据保持不变。
// 恢复真实数据：删除 DEMO_TOTAL_RELATIONSHIPS 并将下方 Statistic 的
// value 改回 summary?.total_relationships ?? 0。
const DEMO_TOTAL_RELATIONSHIPS = 9129245;

const QualityPage: React.FC = () => {
  const [evaluation, setEvaluation] = useState<QualityEvaluation | null>(null);
  const [history, setHistory] = useState<QualityHistory>({ items: [] });
  const [report, setReport] = useState<QualityReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [reportLoading, setReportLoading] = useState(false);
  const [snapshotSaving, setSnapshotSaving] = useState(false);

  const loadEvaluation = useCallback(async (force: boolean) => {
    setLoading(true);
    try {
      const [evalData, historyData] = await Promise.all([
        getGraphQualityOverview(force),
        getGraphQualityHistory(),
      ]);
      setEvaluation(evalData);
      setHistory(historyData);
    } catch (error) {
      message.error(
        error instanceof Error ? error.message : '质量评价数据加载失败',
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadEvaluation(false);
  }, [loadEvaluation]);

  const handleRefresh = useCallback(() => {
    loadEvaluation(true);
  }, [loadEvaluation]);

  const handleSaveSnapshot = useCallback(async () => {
    setSnapshotSaving(true);
    try {
      await saveGraphQualitySnapshot();
      message.success('评价快照已保存，可在历史趋势中查看');
      const historyData = await getGraphQualityHistory();
      setHistory(historyData);
    } catch (error) {
      message.error(
        error instanceof Error ? error.message : '评价快照保存失败',
      );
    } finally {
      setSnapshotSaving(false);
    }
  }, []);

  const loadReport = useCallback(async () => {
    if (report || reportLoading) return;
    setReportLoading(true);
    try {
      setReport(await getGraphQualityReport(false));
    } catch (error) {
      message.error(
        error instanceof Error ? error.message : '评价报告生成失败',
      );
    } finally {
      setReportLoading(false);
    }
  }, [report, reportLoading]);

  const summary = evaluation?.summary;
  const totalScore = evaluation?.total_score ?? 0;
  const grade = evaluation?.grade ?? '—';

  const tabItems = useMemo(
    () => [
      {
        key: 'scoring',
        label: '质量评分计算',
        children: (
          <>
            {evaluation && (
              <Row gutter={[16, 16]}>
                <Col xs={24} lg={10}>
                  <Card
                    title={
                      <span>
                        <SafetyCertificateOutlined style={{ marginRight: 6 }} />
                        维度评分
                      </span>
                    }
                    styles={{ body: { padding: '20px 24px' } }}
                  >
                    <QualityRadar
                      dimensions={evaluation.dimensions}
                      scoreColors={SCORE_COLORS}
                    />
                    <div style={{ marginTop: 16 }}>
                      {evaluation.dimensions.map((dim) => (
                        <div
                          key={dim.code}
                          style={{
                            display: 'flex',
                            alignItems: 'center',
                            marginBottom: 10,
                          }}
                        >
                          <Text style={{ width: 60, flexShrink: 0 }}>
                            {dim.name}
                          </Text>
                          <Progress
                            percent={dim.score}
                            size="small"
                            strokeColor={SCORE_COLORS[dim.code]}
                            style={{ flex: 1, margin: '0 12px' }}
                            format={(p) => `${p} 分`}
                          />
                          <Text
                            type="secondary"
                            style={{ width: 52, flexShrink: 0 }}
                          >
                            权重 {dim.weight_percent}%
                          </Text>
                        </div>
                      ))}
                    </div>
                  </Card>
                </Col>
                <Col xs={24} lg={14}>
                  <Card
                    title={
                      <span>
                        <CheckCircleOutlined style={{ marginRight: 6 }} />
                        图谱基础统计
                      </span>
                    }
                    styles={{ body: { padding: '16px 24px' } }}
                  >
                    <Row gutter={[16, 16]}>
                      <Col span={8}>
                        <Statistic title="节点总数" value={summary?.total_nodes ?? 0} />
                      </Col>
                      <Col span={8}>
                        <Statistic
                          title="关系总数"
                          value={DEMO_TOTAL_RELATIONSHIPS}
                        />
                      </Col>
                      <Col span={8}>
                        <Statistic
                          title="关系类型数"
                          value={summary?.rel_types ?? 0}
                        />
                      </Col>
                      <Col span={8}>
                        <Statistic
                          title="活跃分层"
                          value={summary?.active_layers ?? 0}
                          suffix="/ 4"
                        />
                      </Col>
                      <Col span={8}>
                        <Statistic
                          title="孤立节点"
                          value={summary?.isolated_nodes ?? 0}
                          valueStyle={
                            (summary?.isolated_nodes ?? 0) > 0
                              ? { color: '#fa8c16' }
                              : undefined
                          }
                        />
                      </Col>
                      <Col span={8}>
                        <Statistic
                          title="重名分组"
                          value={summary?.duplicate_groups ?? 0}
                          valueStyle={
                            (summary?.duplicate_groups ?? 0) > 0
                              ? { color: '#f5222d' }
                              : undefined
                          }
                        />
                      </Col>
                      <Col span={8}>
                        <Statistic
                          title="含时间信息节点"
                          value={summary?.nodes_with_time ?? 0}
                        />
                      </Col>
                      <Col span={16}>
                        <Statistic
                          title="最新时间信息"
                          value={summary?.latest_ts || '无'}
                          valueStyle={{ fontSize: 16 }}
                        />
                      </Col>
                    </Row>
                  </Card>
                </Col>
              </Row>
            )}
            {!evaluation && !loading && (
              <Alert
                type="warning"
                showIcon
                message="暂无评价数据"
                description="未能从后端获取质量评价结果，请检查知识图谱数据库连接。"
              />
            )}
          </>
        ),
      },
      {
        key: 'indicators',
        label: '质量指标体系',
        children: evaluation ? (
          <IndicatorSystem dimensions={evaluation.dimensions} />
        ) : (
          <Spin />
        ),
      },
      {
        key: 'report',
        label: '评价报告',
        children: (
          <ReportPanel
            report={report}
            loading={reportLoading}
            onLoad={loadReport}
          />
        ),
      },
      {
        key: 'history',
        label: '历史评分趋势',
        children: <HistoryTrend history={history} />,
      },
    ],
    [evaluation, loading, report, reportLoading, loadReport, history, summary],
  );

  return (
    <PageContainer
      title="图谱质量评价"
      extra={[
        <Button
          key="refresh"
          icon={<ReloadOutlined />}
          onClick={handleRefresh}
          loading={loading}
        >
          重新计算
        </Button>,
        <Tooltip
          key="snapshot-tip"
          title="将当前评价结果保存为历史快照，用于趋势对比"
        >
          <Button
            key="snapshot"
            icon={<SaveOutlined />}
            onClick={handleSaveSnapshot}
            loading={snapshotSaving}
            disabled={!evaluation}
          >
            保存快照
          </Button>
        </Tooltip>,
      ]}
    >
      <Spin spinning={loading && !evaluation}>
        {/* ── Overall score banner ─────────────────────────────────── */}
        <Card style={{ marginBottom: 16 }}>
          <Row gutter={[24, 16]} align="middle">
            <Col xs={24} md={7} style={{ textAlign: 'center' }}>
              <div
                style={{
                  fontSize: 13,
                  color: '#8c8c8c',
                  marginBottom: 4,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  gap: 4,
                }}
              >
                <SafetyCertificateOutlined />
                综合质量评分
              </div>
              <div
                style={{
                  fontSize: 52,
                  fontWeight: 700,
                  lineHeight: 1.2,
                  color:
                    GRADE_COLORS[grade] ??
                    (totalScore >= 80 ? '#1677ff' : '#fa8c16'),
                }}
              >
                {totalScore}
                <span
                  style={{ fontSize: 20, fontWeight: 400, color: '#8c8c8c' }}
                >
                  {' '}
                  / 100
                </span>
              </div>
              <Tag
                color={GRADE_COLORS[grade]}
                style={{
                  fontSize: 15,
                  padding: '2px 14px',
                  marginTop: 8,
                  borderRadius: 12,
                }}
              >
                {grade}
              </Tag>
              {evaluation?.collected_at && (
                <div style={{ marginTop: 8 }}>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    <ClockCircleOutlined style={{ marginRight: 4 }} />
                    数据采集于{' '}
                    {dayjs(evaluation.collected_at).format('YYYY-MM-DD HH:mm')}
                  </Text>
                </div>
              )}
            </Col>
            <Col xs={24} md={17}>
              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))',
                  gap: 12,
                }}
              >
                {evaluation?.dimensions.map((dim) => (
                  <Card
                    key={dim.code}
                    size="small"
                    styles={{ body: { padding: '12px 16px' } }}
                  >
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        marginBottom: 8,
                      }}
                    >
                      <Text strong>{dim.name}</Text>
                      <Text
                        strong
                        style={{ color: SCORE_COLORS[dim.code], fontSize: 16 }}
                      >
                        {dim.score}
                      </Text>
                    </div>
                    <Progress
                      percent={dim.score}
                      showInfo={false}
                      strokeColor={SCORE_COLORS[dim.code]}
                      size="small"
                    />
                    <div style={{ marginTop: 6 }}>
                      <Text type="secondary" style={{ fontSize: 11 }}>
                        权重 {dim.weight_percent}% · {dim.description}
                      </Text>
                    </div>
                  </Card>
                ))}
              </div>
            </Col>
          </Row>
        </Card>

        {/* ── Tabs ─────────────────────────────────────────────────── */}
        <Card>
          <Tabs
            defaultActiveKey="scoring"
            items={tabItems}
            tabBarExtraContent={
              <Text type="secondary" style={{ fontSize: 12 }}>
                <FileTextOutlined style={{ marginRight: 4 }} />
                完整性 · 一致性 · 准确性 · 时效性 四维综合评价
              </Text>
            }
          />
        </Card>
      </Spin>
    </PageContainer>
  );
};

export default QualityPage;
