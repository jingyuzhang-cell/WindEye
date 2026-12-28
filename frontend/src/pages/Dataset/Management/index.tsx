import { PageContainer } from '@ant-design/pro-components';
import { Alert, Typography } from 'antd';
import React, { useEffect } from 'react';

import SampleLibraryCard from '../InstructionPipeline/components/SampleLibraryCard';
import { useInstructionPipelineStore } from '../InstructionPipeline/store';

const { Text } = Typography;

/**
 * 3.4 数据集管理
 *
 * 展示指令流水线生成的样本库（SQLite instructions.db，四域同表、domain 字段区分），
 * 与「多领域微调指令集构建」页底部的样本库为同一组件：
 * 四域统计 + 分页搜索 + 详情/编辑/删除 + JSONL·CSV 导入导出 + 按域清空。
 */
const ManagementPage: React.FC = () => {
  const metaError = useInstructionPipelineStore((s) => s.domainsMeta.error);
  const loadDomains = useInstructionPipelineStore((s) => s.loadDomains);

  // 域统计卡片依赖 /domains 元数据；卡片自身挂载时会拉取样本列表
  useEffect(() => {
    void loadDomains();
  }, [loadDomains]);

  return (
    <PageContainer
      title="数据集管理"
      subTitle="指令流水线生成的微调样本库 — 四域统计 / 搜索 / 编辑 / 导入导出 / 按域清空"
    >
      {metaError && (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 16 }}
          message="后端元数据加载失败"
          description={<Text type="danger">{metaError}（请确认后端服务已运行）</Text>}
        />
      )}

      <SampleLibraryCard />
    </PageContainer>
  );
};

export default ManagementPage;
