import { message, Modal } from 'antd';
import { useCallback, useRef } from 'react';
import { useCrawlStore } from '../store/crawlStore';

export function useCrawlSSE() {
  const store = useCrawlStore();
  const abortRef = useRef<AbortController | null>(null);

  const startCrawl = useCallback(
    async (payload: any) => {
      const controller = new AbortController();
      abortRef.current = controller;
      store.reset();
      if (Array.isArray(payload.sources)) {
        store.setSources(payload.sources);
      }
      store.startTask('pending', payload.max_files ?? 0);
      store.updateProgress({
        stage: 'parsing',
        progress: 0,
        message: '正在连接采集任务...',
      } as API.CrawlStageEvent);
      store.addLog('info', '正在创建采集任务...');

      try {
        // Bypass proxy for SSE streaming — the Umi http-proxy-middleware can
        // buffer text/event-stream responses, blocking real-time progress.
        // Connect directly to the backend (same host, port 8002).
        const apiBase = `http://${window.location.hostname}:8002`;
        const crawlUrl = `${apiBase}/api/v1/pipeline/crawl/run`;
        const response = await fetch(crawlUrl, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-WindEye-Dev-Auth': 'true',
          },
          body: JSON.stringify(payload),
          signal: controller.signal,
        });

        if (!response.ok) {
          const errorMsg = `采集接口请求失败: HTTP ${response.status}`;
          store.failTask(errorMsg);
          store.addLog('error', errorMsg);
          message.error({
            content: errorMsg,
            duration: 5,
            key: 'crawl-error',
          });
          return;
        }

        const reader = response.body?.getReader();
        if (!reader) {
          const errorMsg = '无法读取响应流（浏览器不支持 SSE）';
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
                  case 'start':
                    store.startTask(
                      data.task_id,
                      data.target_files ?? payload.max_files ?? 0,
                    );
                    store.addLog('info', `Task started: ${data.task_id}`);
                    break;
                  case 'stage':
                    store.updateProgress(data);
                    store.addLog('info', `[${data.stage}] ${data.message}`);
                    break;
                  case 'file_collected':
                    store.recordCollectedFile(data);
                    if (data.file?.fileName) {
                      store.addLog('info', `[${data.source}] 已采集 ${data.file.fileName}`);
                    }
                    break;
                  case 'source_result':
                    store.addSourceResult(data);
                    if (data.mode === 'skipped_file_limit') {
                      store.addLog('warning', `[${data.source}] ${data.message || '文件数配额已用尽，已按顺序跳过该来源'}`);
                    }
                    if (data.message) {
                      store.updateProgress({
                        stage: 'crawling',
                        progress: data.files_downloaded > 0 ? 80 : 75,
                        message: data.message,
                      } as API.CrawlStageEvent);
                    }
                    store.addLog(
                      data.error ? 'error' : 'success',
                      `${data.source}: ${data.files_downloaded || 0} files, ${data.records || 0} records${data.error ? ' (error: ' + data.error + ')' : ''}`,
                    );
                    break;
                  case 'cancelled':
                    store.reset();
                    message.info({ content: '采集任务已被取消', duration: 3, key: 'crawl-cancel' });
                    break;
                  case 'complete':
                    // Detect complete failure: all sources errored or zero files
                    const allErrors = (data.source_results || []).every(
                      (item: any) => !!(item.error),
                    );
                    const allEmpty = (data.source_results || []).every(
                      (item: any) => (item.files_downloaded || 0) === 0 && !item.existing_files_skipped,
                    );

                    if (allErrors && (data.source_results || []).length > 0) {
                      // Every source reported an explicit error. Check this before
                      // the empty-result branch because failed sources also have
                      // files_downloaded=0.
                      const errorDetails = (data.source_results || [])
                        .map((item: any) => `${item.source}: ${item.error || '未知错误'}`)
                        .join('; ');
                      store.failTask(errorDetails);
                      message.error({
                        content: `所有数据源爬取均失败！请检查网络连接或交易所网站是否可访问。`,
                        duration: 8,
                        key: 'crawl-error',
                      });
                    } else if ((data.total_files_downloaded || 0) === 0 && allEmpty && (data.source_results || []).length > 0) {
                      // Every source returned zero files and none were skipped — this is a failure to scrape
                      const errorDetails = (data.source_results || [])
                        .map((item: any) => `${item.source}: ${item.error || '未获取到文件'}`)
                        .join('; ');
                      store.failTask(errorDetails);
                      message.warning({
                        content: `本轮爬取未获取到任何文件。可能原因：网站连接失败、反爬虫拦截、或所选日期范围内无公告。请检查后端日志。`,
                        duration: 8,
                        key: 'crawl-empty',
                      });
                    } else if ((data.total_files_downloaded || 0) === 0) {
                      const skipped = (data.source_results || []).reduce(
                        (sum: number, item: any) => sum + (item.existing_files_skipped || 0),
                        0,
                      );
                      store.updateProgress({
                        stage: 'completed',
                        progress: 100,
                        message: skipped > 0
                          ? `采集完成：命中 ${skipped} 份官方文件，均已存在，本次未重复下载。`
                          : '采集完成：所选日期范围内没有发现新的官方 PDF。',
                      } as API.CrawlStageEvent);
                      store.completeTask(data);
                      store.addLog('success', 'Crawl completed');
                      if (skipped > 0) {
                        const limit = data.target_files || 0;
                        const limitNote = limit > 0 ? `（限制下载 ${limit} 份）` : '';
                        message.success({
                          content: `采集完成：本轮扫描命中 ${skipped} 份文件，均已存在于本地，未重复下载。${limitNote}`,
                          duration: 5,
                          key: 'crawl-skipped',
                        });
                      } else {
                        message.info({
                          content: '采集完成：所选日期范围内未发现新的官方 PDF 文件。',
                          duration: 4,
                          key: 'crawl-info',
                        });
                      }
                    } else {
                      // Partial or full success
                      store.completeTask(data);
                      store.addLog('success', 'Crawl completed');
                      const failedSources = (data.source_results || [])
                        .filter((item: any) => !!(item.error))
                        .map((item: any) => item.source);
                      if (failedSources.length > 0) {
                        message.warning({
                          content: `采集部分成功。以下数据源失败：${failedSources.join('、')}`,
                          duration: 5,
                          key: 'crawl-partial',
                        });
                      } else {
                        message.success({
                          content: `采集完成！共获取 ${data.total_files_downloaded || 0} 个文件。`,
                          duration: 4,
                          key: 'crawl-success',
                        });
                      }
                    }
                    break;
                  case 'limit_reached': {
                    const reason = data.reason;
                    if (reason === 'date_range_covered') {
                      store.updateProgress({
                        stage: 'completed',
                        progress: 100,
                        message: data.message || '日期范围内文件已全部采集到本地',
                      } as API.CrawlStageEvent);
                      store.addLog('warning', `[限制触发] ${data.message}`);
                      Modal.warning({
                        title: '日期范围内文件已全部采集',
                        content: '所选日期范围内的文件均已存在于本地，采集已自动取消。\n请扩大日期范围后重新采集。',
                        okText: '知道了',
                      });
                    } else if (reason === 'max_pages_reached') {
                      store.updateProgress({
                        stage: 'completed',
                        progress: 100,
                        message: data.message || '已达到最大爬取页数',
                      } as API.CrawlStageEvent);
                      store.addLog('warning', `[限制触发] ${data.message}`);
                      Modal.warning({
                        title: '已达到最大爬取页数',
                        content: '已爬满设置的最大页数，但仍有数据未采集，采集已自动取消。\n请增大“最大爬取页数”后重新采集。',
                        okText: '知道了',
                      });
                    } else if (reason === 'file_limit_reached') {
                      store.addLog('warning', `[限制触发] ${data.message}`);
                      message.warning({
                        content: data.message || '文件数配额已用尽，后续数据源已按顺序取消',
                        duration: 6,
                        key: 'crawl-file-limit',
                      });
                    }
                    break;
                  }
                  case 'error':
                    store.addLog('error', data.message || data.error || 'Unknown error');
                    store.failTask(data.message || data.error || '采集任务失败');
                    message.error({
                      content: `爬虫任务异常：${data.message || data.error || '未知错误'}`,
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
          store.addLog('error', errorMsg);
          message.error({
            content: `采集任务连接异常：${err.message}。请检查后端服务是否正常运行。`,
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
    store.cancelTask();

    // Notify backend to cancel the running task
    if (taskId && taskId !== 'pending') {
      try {
        await fetch(`/api/v1/pipeline/crawl/cancel/${encodeURIComponent(taskId)}`, {
          method: 'POST',
          headers: { 'X-WindEye-Dev-Auth': 'true' },
        });
      } catch {
        // Backend may already be disconnected — ignore
      }
    }

    // Abort the SSE connection
    abortRef.current?.abort();
    store.reset();
    message.info({ content: '已取消采集任务', duration: 3, key: 'crawl-cancel' });
  }, [store]);

  return { startCrawl, cancelCrawl, isRunning: store.isRunning };
}
