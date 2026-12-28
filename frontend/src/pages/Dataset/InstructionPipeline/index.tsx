import { PageContainer } from '@ant-design/pro-components';
import { Alert, Col, Row, Typography } from 'antd';
import React, { useEffect } from 'react';

import DomainInfoCard from './components/DomainInfoCard';
import PipelineConfigCard from './components/PipelineConfigCard';
import RunProgressCard from './components/RunProgressCard';
import SampleLibraryCard from './components/SampleLibraryCard';
import SourceSelectCard from './components/SourceSelectCard';
import { useInstructionPipeline } from './hooks/useInstructionPipeline';
import { useInstructionPipelineStore } from './store';

const { Text } = Typography;

/**
 * 3.3 多领域微调指令集构建
 *
 * 五阶段流水线（移植自 IntelliData-Forge auto_pipeline）：
 * 解析 → 智能分块 → 文档智能路由 → 按域提示词多轮生成 →
 * 11 策略批量增强 + LLM Critic 质检门 → SQLite 按域存储。
 *
 * 布局：左（16）语料选择 → 流水线配置 → 构建进度；右（8）四域配置信息；
 * 下方整幅：样本库（分页搜索 / 编辑 / 导入导出 / 按域清空）。
 */
const InstructionPipelinePage: React.FC = () => {
  const metaError = useInstructionPipelineStore((s) => s.domainsMeta.error);
  const activeTask = useInstructionPipelineStore((s) => s.domainsMeta.activeTask);
  const loadDomains = useInstructionPipelineStore((s) => s.loadDomains);
  const { attachRunning } = useInstructionPipeline();

  useEffect(() => {
    void loadDomains();
  }, [loadDomains]);

  // 页面加载/刷新时若后端已有运行中任务 → 重连其事件流
  useEffect(() => {
    if (!activeTask) return;
    if (activeTask.status !== 'running' && activeTask.status !== 'pending') return;
    const local = useInstructionPipelineStore.getState().run;
    if (local.taskId === activeTask.taskId) return;
    void attachRunning(activeTask.taskId, activeTask.files ?? []);
  }, [activeTask, attachRunning]);

  return (
    <PageContainer
      title="多领域微调指令集构建"
      subTitle="解析 → 智能分块 → 智能路由 → 按域提示词生成 → 批量增强 + Critic 质检 → 按域入库"
    >
      {metaError && (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 16 }}
          message="后端元数据加载失败"
          description={<Text type="danger">{metaError}（请确认后端服务已运行并已重启到最新代码）</Text>}
        />
      )}

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={16}>
          <SourceSelectCard />
        </Col>
        <Col xs={24} lg={8}>
          <DomainInfoCard />
        </Col>
        <Col xs={24} lg={16}>
          <PipelineConfigCard />
        </Col>
        <Col xs={24} lg={16}>
          <RunProgressCard />
        </Col>
        <Col xs={24}>
          <SampleLibraryCard />
        </Col>
      </Row>
    </PageContainer>
  );
};

export default InstructionPipelinePage;
