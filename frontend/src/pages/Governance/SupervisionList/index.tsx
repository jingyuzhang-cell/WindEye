import { PageContainer } from '@ant-design/pro-components';
import { Tabs } from 'antd';
import React from 'react';
import BlackList from './BlackList';
import SampleLibrary from './SampleLibrary';
import WhiteList from './WhiteList';

/**
 * 监管名单维护
 * Tab：黑名单管理（名单 + 分级比例抽样）/ 白名单管理（名单 + PPS 风险加权抽样）
 *     / 当前抽样样本库（只读展示最近抽取的样本）
 */
const SupervisionList: React.FC = () => {
  const items = [
    { key: 'blacklist', label: '黑名单管理', children: <BlackList /> },
    { key: 'whitelist', label: '白名单管理', children: <WhiteList /> },
    { key: 'sample-library', label: '当前抽样样本库', children: <SampleLibrary /> },
  ];

  return (
    <PageContainer title="监管名单维护">
      <Tabs items={items} />
    </PageContainer>
  );
};

export default SupervisionList;
