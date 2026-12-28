/**
 * 多领域微调指令集构建 — SSE 流水线 hook（两步式）
 *
 * 1) POST /tasks/run-and-execute 拿 taskId
 * 2) fetch GET /tasks/{taskId}/events 直连后端，reader/decoder 逐行解析 → store.applyEvent
 *
 * 事件协议：task_start → (file_start → file_chunked → file_classified →
 * (chunk_start → chunk_note* → sample_saved/rejected* → chunk_complete)×N →
 * file_complete)×N → task_complete | task_cancelled | task_error
 *
 * attachRunning：页面加载时若后端已有运行中任务（GET /domains.activeTask），
 * 直接重连其事件流（已过阶段不回放，文件进度从中途开始聚合）。
 */

import { message } from 'antd';
import { useCallback, useRef } from 'react';

import * as api from '../service';
import { effectiveStrategies, useInstructionPipelineStore } from '../store';
import type { PipelineConfig, SelectedFile, TaskOverridesPayload } from '../types';

const TERMINAL_EVENTS = new Set(['task_complete', 'task_cancelled', 'task_error']);

export function useInstructionPipeline() {
  const store = useInstructionPipelineStore();
  const abortRef = useRef<AbortController | null>(null);

  /** 消费 SSE 事件流直到终态 */
  const consumeStream = useCallback(
    async (taskId: string) => {
      const controller = new AbortController();
      abortRef.current = controller;
      let sawTerminal = false;

      try {
        const sseResponse = await fetch(api.sseEventsUrl(taskId), {
          method: 'GET',
          headers: { 'X-WindEye-Dev-Auth': 'true' },
          signal: controller.signal,
        });

        if (!sseResponse.ok) {
          store.failRun(`SSE 连接失败: HTTP ${sseResponse.status}`);
          message.error({ content: `SSE 连接失败: HTTP ${sseResponse.status}`, duration: 5, key: 'ip-sse-error' });
          return;
        }

        const reader = sseResponse.body?.getReader();
        if (!reader) {
          store.failRun('浏览器不支持 SSE 流式读取');
          return;
        }

        const decoder = new TextDecoder();
        let buffer = '';
        let currentEvent = '';

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split('\n');
          buffer = lines.pop() || '';

          for (const line of lines) {
            if (line.startsWith('event: ')) {
              currentEvent = line.slice(7).trim();
            } else if (line.startsWith('data: ')) {
              let data: Record<string, any>;
              try {
                data = JSON.parse(line.slice(6));
              } catch {
                continue;
              }
              if (currentEvent && !currentEvent.startsWith(':')) {
                store.applyEvent(currentEvent, data);
              }
              if (TERMINAL_EVENTS.has(currentEvent)) {
                sawTerminal = true;
              }
            }
          }
          if (sawTerminal) break;
        }

        // 流结束但未收到终态事件（网络中断等）
        if (!sawTerminal && store.run.isRunning && store.run.taskId === taskId) {
          store.failRun('事件流意外中断，任务可能仍在后台执行，可稍后刷新样本库');
          message.warning({ content: '事件流中断，任务可能仍在后台执行', duration: 5, key: 'ip-sse-warn' });
        }
      } catch (err) {
        if (err instanceof Error && err.name !== 'AbortError') {
          store.failRun(err.message);
          message.error({ content: `事件流异常: ${err.message}`, duration: 6, key: 'ip-sse-error' });
        }
      } finally {
        abortRef.current = null;
        // 任务结束后刷新样本库与域统计
        void store.loadSamples();
        void store.loadDomains();
      }
    },
    [store],
  );

  /** 组装下发覆盖参数（未开启覆盖时只发成本护栏与 skipCritic） */
  const buildOverrides = (config: PipelineConfig): TaskOverridesPayload => {
    const overrides: TaskOverridesPayload = {
      maxChunks: config.maxChunks,
      skipCritic: config.skipCritic,
    };
    if (config.overrideParams) {
      overrides.roundsPerChunk = config.roundsPerChunk;
      overrides.generationsPerChunk = config.generationsPerChunk;
      overrides.strategies = effectiveStrategies(config);
      overrides.criticThreshold = config.criticThreshold;
    }
    return overrides;
  };

  const startPipeline = useCallback(
    async (config: PipelineConfig, files: SelectedFile[]) => {
      if (files.length === 0) {
        message.warning('请先在语料选择中选择至少一个文件');
        return;
      }
      try {
        const run = await api.runTask(config.domain, files, buildOverrides(config));
        store.startRun(run.taskId, files);
        await consumeStream(run.taskId);
      } catch (err) {
        // 409 全局互斥 / 400 参数 / 404 路径错误走这里
        if (err instanceof Error) {
          message.error({ content: `任务启动失败: ${err.message}`, duration: 6, key: 'ip-run-error' });
        }
      }
    },
    [consumeStream, store],
  );

  /** 重连后端已有运行中任务（页面刷新场景） */
  const attachRunning = useCallback(
    async (taskId: string, files: Array<{ domain: string; relPath: string }>) => {
      store.attachRun(taskId, files);
      await consumeStream(taskId);
    },
    [consumeStream, store],
  );

  const cancelPipeline = useCallback(async () => {
    const taskId = store.run.taskId;
    if (!taskId) return;
    try {
      await api.cancelTask(taskId);
      store.cancelRun();
      message.info({ content: '已请求取消任务', duration: 3, key: 'ip-cancel' });
    } catch (err) {
      // 后端可能已结束 — 忽略，等事件流终态
      if (err instanceof Error && !/不在运行中/.test(err.message)) {
        message.warning({ content: `取消请求失败: ${err.message}`, duration: 4, key: 'ip-cancel' });
      }
    }
  }, [store]);

  return { startPipeline, attachRunning, cancelPipeline };
}
