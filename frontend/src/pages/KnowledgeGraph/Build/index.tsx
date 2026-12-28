import { PageContainer } from '@ant-design/pro-components';
import { Tabs } from 'antd';
import React from 'react';
import PolicyRegulationPage from '@/pages/KnowledgeBuild/PolicyRegulationPage';
import RiskEventPage from '@/pages/KnowledgeBuild/RiskEventPage';
import SubjectPage from '@/pages/SubjectPage';

/**
 * 1.3 事理知识图谱构建
 * 统一构建壳：主体层 / 风险特征层 / 法规层。
 * - 主体层：复用 SubjectPage
 * - 风险特征层：复用 RiskEventPage（后端仍调用原 event/feature 接口）
 * - 法规层：复用 PolicyRegulationPage
 */
const BuildPage: React.FC = () => {
  const items = [
    {
      key: 'subject',
      label: '主体层',
      children: <SubjectPage />,
    },
    {
      key: 'risk-feature',
      label: '风险特征层',
      children: <RiskEventPage />,
    },
    {
      key: 'regulation',
      label: '法规层',
      children: <PolicyRegulationPage />,
    },
  ];

  return (
    <PageContainer title="事理知识图谱构建">
      <Tabs defaultActiveKey="risk-feature" destroyOnHidden items={items} />
    </PageContainer>
  );
};

export default BuildPage;
