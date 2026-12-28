import { PageContainer } from '@ant-design/pro-components';
import { Segmented } from 'antd';
import { useEffect, useState } from 'react';
import { useSearchParams } from '@umijs/max';
import { DataDriftView } from './DataDriftView';
import { TextDriftView } from './TextDriftView';

type DriftMode = 'data' | 'text';

export default function DriftPage() {
  const [searchParams] = useSearchParams();
  const urlMode = searchParams.get('mode');
  const [mode, setMode] = useState<DriftMode>(urlMode === 'text' ? 'text' : 'data');

  useEffect(() => {
    if (urlMode === 'data' || urlMode === 'text') setMode(urlMode);
  }, [urlMode]);

  return (
    <PageContainer header={{ title: '漂移评测', breadcrumb: {} }}>
      <div style={{ marginBottom: 12 }}>
        <Segmented<DriftMode>
          size="large"
          value={mode}
          onChange={setMode}
          options={[
            { label: '数值漂移', value: 'data' },
            { label: '文本漂移', value: 'text' },
          ]}
        />
      </div>

      <div style={{ display: mode === 'data' ? 'block' : 'none' }}>
        <DataDriftView active={mode === 'data'} />
      </div>
      <div style={{ display: mode === 'text' ? 'block' : 'none' }}>
        <TextDriftView active={mode === 'text'} />
      </div>
    </PageContainer>
  );
}
