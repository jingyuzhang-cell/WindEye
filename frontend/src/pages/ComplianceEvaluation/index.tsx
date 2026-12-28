import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { PageContainer } from '@ant-design/pro-components'
import { Card, Table, Tag, Typography, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'

const { Text } = Typography

// ── 类型定义 ─────────────────────────────────────────────────────────

interface IndicatorDimension {
  level: 'l1' | 'l2'
  code: string
  name: string
  parentCode?: string | null
  weight?: number | null
}

interface IndicatorDefinition {
  code: string
  l1Code: string
  l2Code: string
  l1Name: string
  l2Name: string
  l3Name: string
  category: string
  weight?: number | null
  baseScore?: number | null
  version?: string | number | null
  status?: string
}

interface IndicatorDefinitionsResponse {
  dimensions: IndicatorDimension[]
  indicators: IndicatorDefinition[]
}

interface EvaluationRecord {
  id: number
  evaluationId: string
  taskId?: number | null
  taskNo?: string | null
  subjectName?: string | null
  totalScore?: number | null
  riskLevel?: string | null
  engineVersion?: string | null
  createdBy?: string | null
  evaluatedAt?: string | null
}

interface EvaluationDetail {
  evaluationId: string
  taskId?: number | null
  subjectName?: string | null
  totalScore?: number | null
  riskLevel?: string | null
  engineVersion?: string | null
  indicators: {
    indicatorCode: string
    l1Code?: string | null
    l2Code?: string | null
    l3Name?: string | null
    category?: string | null
    objectiveScore?: number | null
    subjectiveAdjust?: number | null
    finalScore?: number | null
    evidence?: string | null
    definitionVersion?: number | null
  }[]
}

// ── 文案映射 ─────────────────────────────────────────────────────────

const CATEGORY_META: Record<string, { text: string; color: string }> = {
  data_driven: { text: '数据驱动', color: 'blue' },
  evidence_based: { text: '证据驱动', color: 'green' },
  policy_driven: { text: '政策要求', color: 'orange' },
}

const RISK_LEVEL_META: Record<string, { text: string; color: string }> = {
  high: { text: '高风险', color: 'red' },
  medium: { text: '中风险', color: 'orange' },
  low: { text: '低风险', color: 'green' },
}

/** 权重显示：三级/一级权重按 0~1 归一，<=1 时按百分比展示。 */
const formatWeight = (w?: number | null): string => {
  if (w == null) return '—'
  return w <= 1 ? `${(w * 100).toFixed(1)}%` : `${w}%`
}

const categoryTag = (category: string) => {
  const meta = CATEGORY_META[category] || { text: category || '—', color: 'default' }
  return <Tag color={meta.color}>{meta.text}</Tag>
}

const riskTag = (level?: string | null) => {
  if (!level) return <Text type="secondary">—</Text>
  const meta = RISK_LEVEL_META[level] || { text: level, color: 'default' }
  return <Tag color={meta.color}>{meta.text}</Tag>
}

// ── 指标体系 Tab ─────────────────────────────────────────────────────

interface IndicatorGroup {
  l1Name: string
  l1Code: string
  l1Weight?: number | null
  l2Groups: { l2Name: string; items: IndicatorDefinition[] }[]
}

const groupIndicators = (definitions: IndicatorDefinition[]): IndicatorGroup[] => {
  const byL1 = new Map<string, IndicatorGroup>()
  for (const d of definitions) {
    let group = byL1.get(d.l1Code)
    if (!group) {
      group = {
        l1Name: d.l1Name || d.l1Code,
        l1Code: d.l1Code,
        l1Weight: undefined,
        l2Groups: [],
      }
      byL1.set(d.l1Code, group)
    }
    let l2 = group.l2Groups.find((g) => g.l2Name === d.l2Name)
    if (!l2) {
      l2 = { l2Name: d.l2Name || d.l2Code, items: [] }
      group.l2Groups.push(l2)
    }
    l2.items.push(d)
  }
  return Array.from(byL1.values())
}

function IndicatorSystemView({ loading }: { loading: boolean }) {
  const [dimensions, setDimensions] = useState<IndicatorDimension[]>([])
  const [indicators, setIndicators] = useState<IndicatorDefinition[]>([])

  useEffect(() => {
    fetch('/api/v1/governance/indicator-definitions')
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        return r.json()
      })
      .then((json) => {
        const data: IndicatorDefinitionsResponse = json?.data || {}
        setDimensions(data.dimensions || [])
        setIndicators(data.indicators || [])
      })
      .catch(() => message.error('指标体系加载失败，请确认后端已配置 MySQL 并完成指标种子迁移'))
  }, [])

  const l1Weights = useMemo(() => {
    const m: Record<string, number | null> = {}
    for (const d of dimensions) {
      if (d.level === 'l1') m[d.code] = d.weight ?? null
    }
    return m
  }, [dimensions])

  const groups = useMemo(() => {
    const gs = groupIndicators(indicators)
    for (const g of gs) g.l1Weight = l1Weights[g.l1Code] ?? null
    return gs
  }, [indicators, l1Weights])

  const indicatorColumns: ColumnsType<IndicatorDefinition> = [
    {
      title: '三级指标',
      dataIndex: 'l3Name',
    },
    {
      title: '类别',
      dataIndex: 'category',
      width: 110,
      render: (v: string) => categoryTag(v),
    },
    {
      title: '权重',
      dataIndex: 'weight',
      width: 90,
      render: (v: number | null) => formatWeight(v),
    },
    {
      title: '基础分',
      dataIndex: 'baseScore',
      width: 90,
      render: (v: number | null) => (v == null ? '—' : v),
    },
    {
      title: '版本',
      dataIndex: 'version',
      width: 90,
      render: (v: string | number | null) => (v == null ? '—' : `v${v}`),
    },
  ]

  return (
    <Card loading={loading} style={{ marginBottom: 16 }}>
      {groups.length === 0 && !loading ? (
        <div style={{ textAlign: 'center', color: '#999', padding: 32 }}>
          暂无指标数据，请先运行合规领域指标种子迁移脚本。
        </div>
      ) : (
        groups.map((g) => (
          <Card
            key={g.l1Code}
            size="small"
            title={
              <span>
                {g.l1Name}
                <Tag color="blue" style={{ marginLeft: 8 }}>
                  权重 {formatWeight(g.l1Weight)}
                </Tag>
                <Text type="secondary" style={{ marginLeft: 8, fontWeight: 'normal' }}>
                  {g.l2Groups.length} 个二级维度 · {g.l2Groups.reduce((n, lg) => n + lg.items.length, 0)} 个三级指标
                </Text>
              </span>
            }
            style={{ marginBottom: 12 }}
          >
            {g.l2Groups.map((lg) => (
              <div key={lg.l2Name} style={{ marginBottom: 8 }}>
                <div style={{ margin: '8px 0 4px', fontWeight: 500, color: '#555' }}>{lg.l2Name}</div>
                <Table
                  rowKey="code"
                  size="small"
                  columns={indicatorColumns}
                  dataSource={lg.items}
                  pagination={false}
                />
              </div>
            ))}
          </Card>
        ))
      )}
    </Card>
  )
}

// ── 评价记录 Tab ─────────────────────────────────────────────────────

function EvaluationHistoryView() {
  const [records, setRecords] = useState<EvaluationRecord[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(false)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)

  const load = useCallback(async (p: number, ps: number) => {
    setLoading(true)
    try {
      const resp = await fetch(`/api/v1/governance/evaluations?page=${p}&pageSize=${ps}`)
      const json = await resp.json()
      if (resp.ok) {
        setRecords(json?.data || [])
        setTotal(json?.total || 0)
      } else {
        message.error(json?.message || json?.detail || '评价记录加载失败')
      }
    } catch {
      message.error('请求失败，请检查后端服务')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load(page, pageSize)
  }, [page, pageSize, load])

  const columns: ColumnsType<EvaluationRecord> = [
    { title: '任务编号', dataIndex: 'taskNo', render: (v: string) => v || '—' },
    { title: '评价编号', dataIndex: 'evaluationId', width: 220 },
    { title: '主体', dataIndex: 'subjectName', render: (v: string) => v || '—' },
    {
      title: '综合分',
      dataIndex: 'totalScore',
      width: 100,
      sorter: (a, b) => (a.totalScore ?? 0) - (b.totalScore ?? 0),
      render: (v: number | null) => (v == null ? '—' : v),
    },
    { title: '风险等级', dataIndex: 'riskLevel', width: 110, render: riskTag },
    { title: '引擎版本', dataIndex: 'engineVersion', width: 200, render: (v: string) => v || '—' },
    { title: '评价时间', dataIndex: 'evaluatedAt', width: 180, render: (v: string) => v || '—' },
  ]

  const detailColumns: ColumnsType<EvaluationDetail['indicators'][number]> = [
    { title: '指标编码', dataIndex: 'indicatorCode', width: 220 },
    { title: '指标名称', dataIndex: 'l3Name' },
    {
      title: '类别',
      dataIndex: 'category',
      width: 110,
      render: (v: string) => categoryTag(v),
    },
    { title: '客观分', dataIndex: 'objectiveScore', width: 90 },
    { title: '主观修正', dataIndex: 'subjectiveAdjust', width: 90 },
    {
      title: '最终分',
      dataIndex: 'finalScore',
      width: 90,
      render: (v: number | null) => (v == null ? '—' : <Text strong>{v}</Text>),
    },
    { title: '证据', dataIndex: 'evidence', ellipsis: true },
  ]

  const renderExpanded = useCallback((record: EvaluationRecord) => {
    if (!record.taskId) return null
    return (
      <DetailLoader
        taskId={record.taskId}
        render={(detail) => (
          <Table
            rowKey="indicatorCode"
            size="small"
            columns={detailColumns}
            dataSource={detail.indicators}
            pagination={false}
          />
        )}
      />
    )
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return (
    <Card>
      <Table<EvaluationRecord>
        rowKey="id"
        loading={loading}
        columns={columns}
        dataSource={records}
        expandable={{ expandedRowRender: renderExpanded }}
        pagination={{
          current: page,
          pageSize,
          total,
          showSizeChanger: true,
          showTotal: (t) => `共 ${t} 条评价记录`,
          onChange: (p, ps) => {
            setPage(p)
            setPageSize(ps)
          },
        }}
        locale={{ emptyText: '暂无评价记录' }}
      />
    </Card>
  )
}

/** 展开时按 taskId 拉取最近一次评价明细。 */
function DetailLoader({
  taskId,
  render,
}: {
  taskId: number
  render: (detail: EvaluationDetail) => React.ReactNode
}) {
  const [detail, setDetail] = useState<EvaluationDetail | null>(null)

  useEffect(() => {
    let cancelled = false
    fetch(`/api/v1/governance/tasks/${taskId}/evaluation`)
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        return r.json()
      })
      .then((json) => {
        if (!cancelled) setDetail(json?.data || null)
      })
      .catch(() => {
        if (!cancelled) message.error('评价明细加载失败')
      })
    return () => {
      cancelled = true
    }
  }, [taskId])

  if (!detail) return <div style={{ padding: 12, color: '#999' }}>加载明细中…</div>
  return <div style={{ padding: '4px 16px 12px' }}>{render(detail)}</div>
}

// ── 页面 ─────────────────────────────────────────────────────────────

export default function ComplianceEvaluation() {
  return (
    <PageContainer title="合规指标综合评价">
      <IndicatorSystemView loading={false} />
    </PageContainer>
  )
}
