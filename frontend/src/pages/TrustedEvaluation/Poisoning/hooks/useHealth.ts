/**
 * useHealth — 推理链路健康轮询
 * ============================
 *
 * 30s 轮询一次 /api/v1/poisoning/health。
 * 大项目后端在转发失败时**不抛 5xx**，而是返回 status:"down"，
 * 因此这里不会因为上游挂了而整页报错。
 */

import React from 'react';

import { HEALTH_POLL_INTERVAL_MS } from '../constants';
import { fetchHealth } from '../service';
import type { HealthPayload, HealthState, HealthStatus } from '../types';

const INITIAL: HealthState = {
  status: 'unknown',
  proxy_ready: false,
  upstream: {
    reachable: false,
    status: null,
    device: null,
    model_version: null,
    max_new_tokens: null,
    latency_ms: null,
    error: null,
  },
  upstream_base: '',
  checked_at: 0,
  local_samples: null,
  loading: true,
  error: null,
};

/**
 * 把后端返回的任意形状归一化成 `HealthState`。
 *
 * 三重容错，任何一层缺失都不该让页面崩：
 *  1. 对方可能包了 `{code,msg,success,data}`（正常情况），也可能没包；
 *  2. `upstream` 可能整个缺失；
 *  3. `upstream` 内部字段可能缺项。
 *
 * 历史事故：`fetchHealth` 曾以 `unwrap = false` 调用，拿到的 payload 是信封本身、
 * 没有 `upstream` 键，`health.upstream.reachable` 抛 TypeError，表现为全站
 * 「Something went wrong. Cannot read properties of undefined (reading 'reachable')」。
 */
function normalize(raw: unknown): HealthState {
  const obj =
    raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {};
  const inner =
    obj.data && typeof obj.data === 'object'
      ? (obj.data as Partial<HealthPayload>)
      : (obj as Partial<HealthPayload>);

  const up: Partial<HealthPayload['upstream']> = inner.upstream ?? {};

  return {
    status: (inner.status as HealthStatus | undefined) ?? 'unknown',
    proxy_ready: Boolean(inner.proxy_ready),
    upstream: {
      reachable: Boolean(up.reachable),
      status: up.status ?? null,
      device: up.device ?? null,
      model_version: up.model_version ?? null,
      max_new_tokens: up.max_new_tokens ?? null,
      latency_ms: up.latency_ms ?? null,
      error: up.error ?? null,
    },
    upstream_base:
      typeof inner.upstream_base === 'string' ? inner.upstream_base : '',
    checked_at: typeof inner.checked_at === 'number' ? inner.checked_at : 0,
    // 旧版后端没有这个字段 → null，健康条自动隐藏该段
    local_samples:
      inner.local_samples && typeof inner.local_samples === 'object'
        ? (inner.local_samples as HealthPayload['local_samples'])
        : null,
    loading: false,
    error: null,
  };
}

export interface UseHealthReturn {
  health: HealthState;
  /** 是否处于加载中（首次或手动刷新） */
  loading: boolean;
  /** 便捷：上游是否可达 */
  reachable: boolean;
  refresh: () => Promise<void>;
}

function useHealth(): UseHealthReturn {
  const [health, setHealth] = React.useState<HealthState>(INITIAL);
  const mounted = React.useRef(true);

  React.useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const refresh = React.useCallback(async () => {
    setHealth((prev) => ({ ...prev, loading: true }));
    try {
      const payload = await fetchHealth();
      if (!mounted.current) return;
      setHealth(normalize(payload));
    } catch (err) {
      if (!mounted.current) return;
      setHealth((prev) => ({
        ...prev,
        status: 'down',
        loading: false,
        error: err instanceof Error ? err.message : String(err),
      }));
    }
  }, []);

  React.useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => {
      void refresh();
    }, HEALTH_POLL_INTERVAL_MS);

    // 切回标签页时立刻补一次，避免长时间后台导致状态过期
    const onVisible = () => {
      if (document.visibilityState === 'visible') void refresh();
    };
    document.addEventListener('visibilitychange', onVisible);

    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [refresh]);

  return {
    health,
    loading: health.loading,
    reachable: health.upstream.reachable,
    refresh,
  };
}

export default useHealth;
