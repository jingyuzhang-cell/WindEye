/**
 * RawJSONCard — 原始响应（折叠）
 * ==============================
 *
 * 默认折叠，避免抢占视觉焦点。
 * 深色底 + 等宽字体，与代码块语义一致。
 *
 * ⚠️ 深色底是**代码块惯例**（非主题色），在浅色主题下同样成立。
 */

import { CheckOutlined, CopyOutlined } from '@ant-design/icons';
import { ProCard } from '@ant-design/pro-components';
import { Button, Collapse, Typography, message } from 'antd';
import React from 'react';

const { Text } = Typography;

interface Props {
  raw: unknown;
}

const RawJSONCard: React.FC<Props> = ({ raw }) => {
  const [copied, setCopied] = React.useState(false);

  const text = raw === null || raw === undefined ? '' : JSON.stringify(raw, null, 2);

  const copy = React.useCallback(async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      message.success('已复制到剪贴板');
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      message.warning('当前环境不支持剪贴板，请手动选择复制');
    }
  }, [text]);

  return (
    <ProCard bordered size="small" bodyStyle={{ padding: 0 }} style={{ marginBottom: 12 }}>
      <Collapse
        ghost
        bordered={false}
        defaultActiveKey={[]}
        items={[
          {
            key: 'raw',
            label: (
              <Text strong style={{ fontSize: 13 }}>
                原始响应{' '}
                <Text type="secondary" style={{ fontWeight: 400, fontSize: 12 }}>
                  (JSON)
                </Text>
              </Text>
            ),
            extra: text ? (
              <Button
                size="small"
                type="text"
                icon={copied ? <CheckOutlined /> : <CopyOutlined />}
                onClick={(e) => {
                  e.stopPropagation();
                  void copy();
                }}
              >
                {copied ? '已复制' : '复制'}
              </Button>
            ) : null,
            children: (
              <pre
                style={{
                  maxHeight: 320,
                  overflow: 'auto',
                  background: '#1f1f1f',
                  color: '#e6e6e6',
                  fontSize: 11,
                  lineHeight: 1.65,
                  padding: '10px 12px',
                  margin: 0,
                  borderRadius: 4,
                }}
              >
                {text || '—'}
              </pre>
            ),
          },
        ]}
      />
    </ProCard>
  );
};

export default RawJSONCard;
