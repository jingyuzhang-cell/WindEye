/**
 * useAudit — 检测提交
 * ====================
 *
 * 只负责：提交 → 置状态 → 保存结果 / 错误。
 * 输入表单状态由页面自己持有（index.tsx 的 form），保持单一数据源。
 */

import React from 'react';

import { submitAudit } from '../service';
import type { AuditFormState, AuditResult, HealthState } from '../types';

export interface UseAuditReturn {
  auditing: boolean;
  error: string | null;
  result: AuditResult | null;
  /** 提交时刻的健康快照（用于结果区展示当时的链路状态） */
  health: HealthState | null;
  submit: (form: AuditFormState) => Promise<void>;
  reset: () => void;
}

export function useAudit(healthSnapshot?: HealthState): UseAuditReturn {
  const [auditing, setAuditing] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [result, setResult] = React.useState<AuditResult | null>(null);
  const [health, setHealth] = React.useState<HealthState | null>(null);

  const mounted = React.useRef(true);
  React.useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const submit = React.useCallback(
    async (form: AuditFormState) => {
      setAuditing(true);
      setError(null);
      setResult(null);
      setHealth(healthSnapshot ?? null);

      try {
        const data = await submitAudit(form);
        if (!mounted.current) return;
        setResult(data);
      } catch (err) {
        if (!mounted.current) return;
        setError(err instanceof Error ? err.message : String(err));
      } finally {
        if (mounted.current) setAuditing(false);
      }
    },
    [healthSnapshot],
  );

  const reset = React.useCallback(() => {
    setResult(null);
    setError(null);
    setHealth(null);
  }, []);

  return { auditing, error, result, health, submit, reset };
}
