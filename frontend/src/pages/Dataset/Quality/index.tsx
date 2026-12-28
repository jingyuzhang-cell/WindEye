import { PageContainer } from '@ant-design/pro-components';
import FeaturePlaceholder from '@/components/FeaturePlaceholder';
import React from 'react';

/**
 * 3.5 数据集质量评价（待开发）
 */
const QualityPage: React.FC = () => (
  <PageContainer title="数据集质量评价">
    <FeaturePlaceholder
      title="数据集质量评价"
      description={
        '对多领域数据集进行质量分析与评价，覆盖去重率、完整性、多样性等维度。'
      }
      plannedCapabilities={[
        '质量指标统计',
        '质量分析图表',
        '质量评价报告',
        '历史质量对比',
      ]}
    />
  </PageContainer>
);

export default QualityPage;
