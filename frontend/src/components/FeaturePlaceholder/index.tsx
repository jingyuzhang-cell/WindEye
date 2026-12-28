import { AppstoreOutlined } from '@ant-design/icons';
import { ProCard } from '@ant-design/pro-components';
import { List, Tag, Typography } from 'antd';
import React from 'react';

const { Paragraph, Text, Title } = Typography;

export type FeatureStatus = 'PLACEHOLDER' | 'PARTIAL';

export interface FeaturePlaceholderProps {
  /** 功能名称 */
  title: string;
  /** 功能说明 */
  description: string;
  /** 计划能力清单 */
  plannedCapabilities: string[];
  /** 状态：PLACEHOLDER=待开发；PARTIAL=部分实现（已有能力单独展示） */
  status?: FeatureStatus;
  /** 附加说明（如已复用的底层能力） */
  note?: string;
  /** 已实现能力的真实内容区域（status=PARTIAL 时展示） */
  children?: React.ReactNode;
}

const STATUS_META: Record<FeatureStatus, { color: string; text: string }> = {
  PLACEHOLDER: { color: 'default', text: '待开发' },
  PARTIAL: { color: 'processing', text: '部分实现' },
};

/**
 * 统一待开发占位组件。
 * 仅用于展示功能定义与计划能力，不调用任何假 API，不渲染假数据。
 */
const FeaturePlaceholder: React.FC<FeaturePlaceholderProps> = ({
  title,
  description,
  plannedCapabilities,
  status = 'PLACEHOLDER',
  note,
  children,
}) => {
  const meta = STATUS_META[status];

  return (
    <ProCard
      direction="column"
      style={{ maxWidth: 880, margin: '0 auto' }}
      bodyStyle={{ padding: 40 }}
    >
      <div style={{ textAlign: 'center', marginBottom: 24 }}>
        <AppstoreOutlined style={{ fontSize: 48, color: '#bfbfbf' }} />
        <Title level={4} style={{ marginTop: 16, marginBottom: 4 }}>
          {title}
        </Title>
        <Tag color={meta.color} style={{ marginBottom: 8 }}>
          {meta.text}
        </Tag>
        <Paragraph type="secondary" style={{ marginBottom: 0, whiteSpace: 'pre-wrap' }}>
          {description}
        </Paragraph>
      </div>

      {children ? (
        <div style={{ marginBottom: 24 }}>{children}</div>
      ) : null}

      <ProCard
        title="计划能力"
        size="small"
        type="inner"
        style={{ marginBottom: note ? 16 : 0 }}
      >
        <List
          size="small"
          dataSource={plannedCapabilities}
          renderItem={(item) => <List.Item>{item}</List.Item>}
        />
      </ProCard>

      {note ? (
        <Paragraph type="secondary" style={{ marginBottom: 0, fontSize: 12 }}>
          <Text type="secondary">备注：</Text>
          {note}
        </Paragraph>
      ) : null}

      {status === 'PLACEHOLDER' ? (
        <Paragraph
          type="secondary"
          style={{ marginTop: 16, marginBottom: 0, fontSize: 12, textAlign: 'center' }}
        >
          当前业务能力尚未接入
        </Paragraph>
      ) : null}
    </ProCard>
  );
};

export default FeaturePlaceholder;
