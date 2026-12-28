import { message } from 'antd';
import { useCallback, useRef } from 'react';
import type { CrawlConfig, CrawlFile, SourceProgress, SourceResult } from '../store/riskEventCrawlStore';
import { useRiskEventCrawlStore } from '../store/riskEventCrawlStore';

export function useRiskEventCrawl() {
  const store = useRiskEventCrawlStore();
  const abortRef = useRef<AbortController | null>(null);

  const startCrawl = useCallback(
    async (config: CrawlConfig) => {
      const controller = new AbortController();
      abortRef.current = controller;
      store.reset();

      const apiBase = `http://${window.location.hostname}:8002`;
      const runUrl = `${apiBase}/api/v1/crawl/risk-events/run-and-execute`;

      try {
        // ── Step 1: Create + execute task ──
        const runResponse = await fetch(runUrl, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-WindEye-Dev-Auth': 'true',
          },
          body: JSON.stringify({
            sources: config.sources,
            date_start: config.dateStart || undefined,
            date_end: config.dateEnd || undefined,
            keywords: config.keywords,
            max_pages: config.maxPages,
            max_files: config.maxFiles,
          }),
          signal: controller.signal,
        });

        if (!runResponse.ok) {
          const err = await runResponse.json().catch(() => ({ detail: `HTTP ${runResponse.status}` }));
          const errorMsg = err.detail || `采集任务创建失败: HTTP ${runResponse.status}`;
          store.failTask(errorMsg);
          message.error({ content: errorMsg, duration: 5, key: 'crawl-error' });
          return;
        }

        const { taskId } = await runResponse.json();
        store.startTask(taskId, config);

        // ── Step 2: Connect SSE stream ──
        const eventsUrl = `${apiBase}/api/v1/crawl/risk-events/${taskId}/events`;
        const sseResponse = await fetch(eventsUrl, {
          method: 'GET',
          headers: { 'X-WindEye-Dev-Auth': 'true' },
          signal: controller.signal,
        });

        if (!sseResponse.ok) {
          const errorMsg = `SSE 连接失败: HTTP ${sseResponse.status}`;
          store.failTask(errorMsg);
          message.error({ content: errorMsg, duration: 5, key: 'crawl-error' });
          return;
        }

        const reader = sseResponse.body?.getReader();
        if (!reader) {
          const errorMsg = '浏览器不支持 SSE';
          store.failTask(errorMsg);
          message.error({ content: errorMsg, duration: 5, key: 'crawl-error' });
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
              try {
                const data = JSON.parse(line.slice(6));

                switch (currentEvent) {
                  case 'task_start':
                    store.addLog('info', `任务开始: ${data.taskId}, 来源: ${data.sources?.join(', ')}`);
                    break;

                  case 'source_start':
                    store.addLog('info', `${data.sourceLabel || data.source} 开始采集`, data.source);
                    break;

                  case 'source_progress':
                    store.updateSourceProgress(data as SourceProgress);
                    break;

                  case 'file_downloaded':
                    store.addFile(data as CrawlFile);
                    if (data.fileName) {
                      store.addLog('info', data.isExisting ? `已存在: ${data.fileName}` : `已下载: ${data.fileName}`, data.source);
                    }
                    break;

                  case 'source_complete':
                    store.setSourceResult(data as SourceResult);
                    break;

                  case 'task_cancelled':
                    store.cancelTask();
                    message.info({ content: '采集任务已取消', duration: 3, key: 'crawl-cancel' });
                    break;

                  case 'task_complete': {
                    const allFailed = (data.sourceResults || []).every(
                      (r: SourceResult) => r.status === 'failed',
                    );
                    const allEmpty = (data.sourceResults || []).every(
                      (r: SourceResult) => r.downloaded === 0 && r.matched === 0,
                    );

                    if (allFailed && data.sourceResults?.length > 0) {
                      const details = data.sourceResults
                        .map((r: SourceResult) => `${r.sourceLabel}: ${r.error || '未知错误'}`)
                        .join('; ');
                      store.failTask(details);
                      message.error({
                        content: '所有数据源采集均失败！',
                        duration: 8,
                        key: 'crawl-error',
                      });
                    } else if (data.totalFilesDownloaded === 0 && allEmpty && data.sourceResults?.length > 0) {
                      store.failTask('所有数据源均未获取到文件');
                      message.warning({
                        content: '本轮采集未获取到任何文件。',
                        duration: 8,
                        key: 'crawl-empty',
                      });
                    } else {
                      store.completeTask({
                        totalFilesDownloaded: data.totalFilesDownloaded || 0,
                        totalFilesSkipped: data.totalFilesSkipped || 0,
                        sourceResults: data.sourceResults || [],
                      });
                      const failedSources = (data.sourceResults || [])
                        .filter((r: SourceResult) => r.status === 'failed')
                        .map((r: SourceResult) => r.sourceLabel);
                      if (failedSources.length > 0) {
                        message.warning({
                          content: `采集部分成功。失败: ${failedSources.join('、')}`,
                          duration: 5,
                          key: 'crawl-partial',
                        });
                      } else {
                        message.success({
                          content: `采集完成！共 ${data.totalFilesDownloaded || 0} 个文件`,
                          duration: 4,
                          key: 'crawl-success',
                        });
                      }
                    }
                    break;
                  }

                  case 'task_error':
                    store.failTask(data.error || '未知错误');
                    message.error({
                      content: `采集任务异常: ${data.error}`,
                      duration: 8,
                      key: 'crawl-error',
                    });
                    break;
                }
              } catch {
                // skip invalid JSON lines
              }
            }
          }
        }
      } catch (err: any) {
        if (err.name !== 'AbortError') {
          const errorMsg = `连接失败: ${err.message}`;
          store.failTask(errorMsg);
          message.error({
            content: `采集任务连接异常: ${err.message}`,
            duration: 8,
            key: 'crawl-error',
          });
        }
      }
    },
    [store],
  );

  const cancelCrawl = useCallback(async () => {
    const taskId = store.taskId;
    if (!taskId) return;

    try {
      await fetch(
        `http://${window.location.hostname}:8002/api/v1/crawl/risk-events/${taskId}/cancel`,
        {
          method: 'POST',
          headers: { 'X-WindEye-Dev-Auth': 'true' },
        },
      );
    } catch {
      // ignore — backend may be disconnected
    }

    abortRef.current?.abort();
    store.cancelTask();
    message.info({ content: '已取消采集任务', duration: 3, key: 'crawl-cancel' });
  }, [store]);

  return { startCrawl, cancelCrawl, isRunning: store.isRunning };
}
