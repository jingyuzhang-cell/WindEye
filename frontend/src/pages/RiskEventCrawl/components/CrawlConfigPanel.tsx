import { Button, Card, Checkbox, DatePicker, Form, InputNumber, Space, Tag } from 'antd';
import { ThunderboltOutlined, PlayCircleOutlined } from '@ant-design/icons';
import type { CrawlConfig } from '../store/riskEventCrawlStore';

const { RangePicker } = DatePicker;

const EXCHANGE_OPTIONS = [
  { value: 'sse', label: '上交所 (SSE)', color: 'blue' },
  { value: 'szse', label: '深交所 (SZSE)', color: 'green' },
  { value: 'bse', label: '北交所 (BSE)', color: 'orange' },
  { value: 'csrc', label: '中国证券监督管理委员会 (CSRC)', color: 'red' },
];

interface Props {
  config: CrawlConfig;
  isRunning: boolean;
  onChange: (partial: Partial<CrawlConfig>) => void;
  onStart: () => void;
}

export default function CrawlConfigPanel({ config, isRunning, onChange, onStart }: Props) {
  return (
    <Card
      title={
        <Space>
          <ThunderboltOutlined />
          <span>采集配置</span>
        </Space>
      }
      style={{ marginBottom: 16 }}
    >
      <Form layout="vertical" size="small">
        {/* ── Exchange selection ── */}
        <Form.Item label="采集来源">
          <Checkbox.Group
            options={EXCHANGE_OPTIONS}
            value={config.sources}
            onChange={(checkedValues) => onChange({ sources: checkedValues as string[] })}
            disabled={isRunning}
          />
        </Form.Item>

        {/* ── Date range ── */}
        <Form.Item label="日期范围（可选）">
          <RangePicker
            style={{ width: '100%' }}
            placeholder={['开始日期', '结束日期']}
            disabled={isRunning}
            onChange={(dates) => {
              if (dates && dates[0] && dates[1]) {
                onChange({
                  dateStart: dates[0].format('YYYY-MM-DD'),
                  dateEnd: dates[1].format('YYYY-MM-DD'),
                });
              } else {
                onChange({ dateStart: '', dateEnd: '' });
              }
            }}
          />
        </Form.Item>

        {/* ── Limits ── */}
        <Form.Item label="采集限制">
          <Space>
            <span>每源最多</span>
            <InputNumber
              min={1}
              max={50}
              value={config.maxPages}
              onChange={(v) => onChange({ maxPages: v ?? 5 })}
              disabled={isRunning}
              style={{ width: 70 }}
            />
            <span>页，</span>
            <InputNumber
              min={0}
              max={500}
              value={config.maxFiles}
              onChange={(v) => onChange({ maxFiles: v ?? 0 })}
              disabled={isRunning}
              style={{ width: 70 }}
            />
            <span>个文件 (0=不限)</span>
          </Space>
        </Form.Item>

        {/* ── Start button ── */}
        <Form.Item>
          <Button
            type="primary"
            icon={<PlayCircleOutlined />}
            onClick={onStart}
            disabled={isRunning || config.sources.length === 0}
            loading={isRunning}
            size="large"
            block
          >
            {isRunning ? '采集中...' : '开始采集'}
          </Button>
        </Form.Item>
      </Form>
    </Card>
  );
}
