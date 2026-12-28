import { PageContainer } from '@ant-design/pro-components';
import FeaturePlaceholder from '@/components/FeaturePlaceholder';
import React from 'react';

/**
 * 1.1 演化机理指标体系（待开发）
 * 用于维护风险演化机理相关指标、指标定义、计算口径、权重和版本信息。
 */
const IndicatorSystemPage: React.FC = () => (
  <PageContainer title="演化机理指标体系">
    <FeaturePlaceholder
      title="演化机理指标体系"
      description={
        '用于维护风险演化机理相关指标、指标定义、计算口径、权重和版本信息。'
      }
      plannedCapabilities={[
        '指标体系展示',
        '指标配置',
        '指标计算规则',
        '指标版本管理',
      ]}
    />
  </PageContainer>
);

export default IndicatorSystemPage;
