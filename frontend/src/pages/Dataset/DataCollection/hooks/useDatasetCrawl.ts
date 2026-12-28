/**
 * 多领域数据采集 — SSE 采集 hook（两步式）
 *
 * 1) POST /{domain}/crawl/run-and-execute 拿 taskId
 * 2) fetch GET /tasks/{taskId}/events 直连后端，reader/decoder 逐行解析
 *    （umi dev proxy 会缓冲 event-stream，必须走 WINDEYE_SSE_BASE 直连）
 *
 * 事件协议：task_start → (source_start → source_progress* → file_downloaded*
 * → source_complete)×N → task_complete | task_cancelled | task_error
 */

import { message } from 'antd';
import { useCallback, useRef } from 'react';

import * as api from '../service';
import { useDatasetCollectionStore } from '../store';
import type {
  DatasetCrawlConfig,
  DatasetDomainKey,
  SourceResult,
} from '../types';

export function useDatasetCrawl(domain: DatasetDomainKey) {
  const store = useDatasetCollectionStore();
  const abortRef = useRef<AbortController | null>(null);

  const startCrawl = useCallback(
    async (config: DatasetCrawlConfig) => {
      // 前置守卫：该域已有任务运行中则直接拒绝，不发请求、不破坏现有运行态。
      // 后端同域互斥本会返 409，这里先拦，避免一次无谓往返与误显"采集失败"。
      const existing = store.getRun(domain);
      if (existing.isRunning && existing.taskId) {
        message.warning({
          content: '该数据域已有采集任务进行中，请等待完成或取消后再试',
          duration: 4,
          key: 'dataset-crawl-busy',
        });
        return;
      }

      const controller = new AbortController();
      abortRef.current = controller;

      try {
        // ── Step 1: 创建并执行任务 ──
        const run = await api.runCrawl(domain, config);
        // 投研/风险事件域的子阶段用中文来源标签，其余域标签 = 阶段名本身
        const investLabels = new Map(
          store.domainsMeta.investSources.map((o) => [o.name, o.label]),
        );
        const riskLabels = new Map(
          store.domainsMeta.riskEventSources.map((o) => [o.name, o.label]),
        );
        const stages: Array<[string, string]> = run.sources.map((s) => [
          s,
          riskLabels.get(s) || investLabels.get(s) || s,
        ]);
        store.startTask(domain, run.taskId, config, stages);
        store.addLog(domain, 'info', `子阶段: ${run.sources.join('、')}`);

        // ── Step 2: 连接 SSE 流 ──
        const sseResponse = await fetch(api.sseEventsUrl(run.taskId), {
          method: 'GET',
          headers: { 'X-WindEye-Dev-Auth': 'true' },
          signal: controller.signal,
        });

        if (!sseResponse.ok) {
          const errorMsg = `SSE 连接失败: HTTP ${sseResponse.status}`;
          store.failTask(domain, errorMsg);
          message.error({
            content: errorMsg,
            duration: 5,
            key: 'dataset-crawl-error',
          });
          return;
        }

        const reader = sseResponse.body?.getReader();
        if (!reader) {
          const errorMsg = '浏览器不支持 SSE 流式读取';
          store.failTask(domain, errorMsg);
          message.error({
            content: errorMsg,
            duration: 5,
            key: 'dataset-crawl-error',
          });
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
              let data: any;
              try {
                data = JSON.parse(line.slice(6));
              } catch {
                continue;
              }

              switch (currentEvent) {
                case 'task_start':
                  store.addLog(
                    domain,
                    'info',
                    `任务开始: ${data.taskId}，子阶段: ${(data.sources || []).join('、')}`,
                  );
                  break;

                case 'source_start':
                  store.addLog(
                    domain,
                    'info',
                    `${data.sourceLabel || data.source} 开始采集`,
                    data.source,
                  );
                  break;

                case 'source_progress':
                  store.updateStageProgress(domain, data);
                  break;

                case 'file_downloaded':
                  store.addFile(domain, data);
                  store.addLog(
                    domain,
                    'info',
                    data.isExisting
                      ? `已存在: ${data.fileName}`
                      : `已保存: ${data.fileName}`,
                    data.source,
                  );
                  break;

                case 'source_complete':
                  store.setStageResult(domain, data as SourceResult);
                  break;

                case 'task_cancelled':
                  store.cancelTask(domain);
                  message.info({
                    content: '采集任务已取消',
                    duration: 3,
                    key: 'dataset-crawl-cancel',
                  });
                  break;

                case 'task_complete': {
                  const sourceResults: SourceResult[] =
                    data.sourceResults || [];
                  const allFailed =
                    sourceResults.length > 0 &&
                    sourceResults.every((r) => r.status === 'failed');

                  if (allFailed) {
                    const details = sourceResults
                      .map((r) => `${r.sourceLabel}: ${r.error || '未知错误'}`)
                      .join('; ');
                    store.failTask(domain, details);
                    message.error({
                      content: '所有子阶段采集均失败！',
                      duration: 8,
                      key: 'dataset-crawl-error',
                    });
                  } else {
                    store.completeTask(domain, {
                      status: data.status || 'completed',
                      totalFilesDownloaded: data.totalFilesDownloaded || 0,
                      totalFilesSkipped: data.totalFilesSkipped || 0,
                      totalFiles: data.totalFiles || 0,
                      sourceResults,
                    });
                    const failedStages = sourceResults
                      .filter((r) => r.status === 'failed')
                      .map((r) => r.sourceLabel);
                    if (failedStages.length > 0) {
                      message.warning({
                        content: `采集部分完成，失败子阶段: ${failedStages.join('、')}`,
                        duration: 5,
                        key: 'dataset-crawl-partial',
                      });
                    } else {
                      message.success({
                        content: `采集完成！本次新下载 ${data.totalFilesDownloaded || 0} 个文件`,
                        duration: 4,
                        key: 'dataset-crawl-success',
                      });
                    }
                  }
                  void store.refreshFileList(domain);
                  break;
                }

                case 'task_error':
                  store.failTask(domain, data.error || '未知错误');
                  message.error({
                    content: `采集任务异常: ${data.error}`,
                    duration: 8,
                    key: 'dataset-crawl-error',
                  });
                  break;

                default:
                  break;
              }
            }
          }
        }

        // 流结束但未收到终态事件（如网络中断）
        const runState = store.getRun(domain);
        if (runState.isRunning && runState.taskId === run.taskId) {
          store.failTask(
            domain,
            '事件流意外中断，请刷新文件列表查看已完成部分',
          );
        }
      } catch (err) {
        // runCrawl 抛出的业务错误走这里（409 同域互斥 / 网络错误等）
        if (err instanceof Error && err.name !== 'AbortError') {
          if (err instanceof api.ApiError && err.status === 409) {
            // 同域已有任务进行中（后端互斥）— 不破坏现有运行态，仅提示
            message.warning({
              content: '该数据域已有采集任务进行中，请等待完成或取消后再试',
              duration: 4,
              key: 'dataset-crawl-busy',
            });
          } else {
            store.failTask(domain, err.message);
            message.error({
              content: `采集启动失败: ${err.message}`,
              duration: 6,
              key: 'dataset-crawl-error',
            });
          }
        }
      }
    },
    [domain, store],
  );

  const cancelCrawl = useCallback(async () => {
    const taskId = store.getRun(domain).taskId;
    if (!taskId) return;

    try {
      await api.cancelCrawl(taskId);
    } catch {
      // 后端可能已结束任务 — 忽略，本地置为取消态
    }

    abortRef.current?.abort();
    store.cancelTask(domain);
    void store.refreshFileList(domain);
    message.info({
      content: '已请求取消采集任务',
      duration: 3,
      key: 'dataset-crawl-cancel',
    });
  }, [domain, store]);

  const run = store.getRun(domain);

  return { startCrawl, cancelCrawl, isRunning: run.isRunning };
}
