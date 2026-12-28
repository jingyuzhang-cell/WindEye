/**
 * 轻量轮询 hook：拿到 task_id 后以 ~2s 间隔轮询 GET /tasks/{id}，
 * 直到任务进入终态（completed/failed/cancelled）后停止。
 *
 * 用法（见各类型页面）：
 *   const { task, start, refresh, cancel, submitting, reset, view } = useEvalTask();
 *   onSubmit 里 await start({ evalType, params })；
 *   之后 task.status 驱动进度条/结果渲染。
 *   历史表「查看结果」→ await view(task_id) 把该条历史的一次性详情拉进结果区。
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import type { LLMEvalType, LLMTaskDetail, LLMTaskStatus } from '@/services/trusted-evaluation/llmEval';
import { getLLMTask, isTerminalStatus, runLLMEval, cancelLLMTask } from '@/services/trusted-evaluation/llmEval';

const POLL_MS = 2000;

export function useEvalTask() {
  const [task, setTask] = useState<LLMTaskDetail | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string>();
  const timerRef = useRef<number | undefined>(undefined);
  const taskIdRef = useRef<string | null>(null);

  const clearTimer = useCallback(() => {
    if (timerRef.current !== undefined) {
      window.clearInterval(timerRef.current);
      timerRef.current = undefined;
    }
  }, []);

  // 轮询单次：拉取任务详情并刷新；进终态则停。
  const pollOnce = useCallback(async () => {
    const tid = taskIdRef.current;
    if (!tid) return;
    try {
      const detail = await getLLMTask(tid);
      setTask(detail);
      if (isTerminalStatus(detail.status as LLMTaskStatus)) {
        clearTimer();
      }
    } catch {
      // 单次轮询失败不中断（后端可能正重启等）；交由下次轮询恢复。
    }
  }, [clearTimer]);

  const start = useCallback(
    async (opts: { evalType: LLMEvalType; params: Record<string, unknown> }) => {
      setSubmitting(true);
      setSubmitError(undefined);
      clearTimer();
      try {
        const res = await runLLMEval(opts.evalType, opts.params);
        taskIdRef.current = res.task_id;
        setTask({ task_id: res.task_id, eval_type: opts.evalType, status: 'queued', created_at: '', started_at: '', finished_at: '', progress: { stage: '已提交', done: 0, total: 0 } });
        // 立即拉一次，再起轮询
        await pollOnce();
        timerRef.current = window.setInterval(pollOnce, POLL_MS);
        return res;
      } catch (e: any) {
        setSubmitError(e?.message || '提交评测失败');
        throw e;
      } finally {
        setSubmitting(false);
      }
    },
    [clearTimer, pollOnce],
  );

  const refresh = useCallback(async () => {
    await pollOnce();
  }, [pollOnce]);

  const cancel = useCallback(async () => {
    const tid = taskIdRef.current;
    if (!tid) return;
    try {
      await cancelLLMTask(tid);
    } finally {
      // 后端置 cancelled（或即将终态），停止轮询并刷新一次
      clearTimer();
      await pollOnce();
    }
  }, [clearTimer, pollOnce]);

  const reset = useCallback(() => {
    clearTimer();
    taskIdRef.current = null;
    setTask(null);
    setSubmitError(undefined);
  }, [clearTimer]);

  /**
   * 历史回看：把某个已完成/终态任务的一次性详情拉进当前结果区渲染。
   * 该任务不再轮询、也不可取消（taskIdRef 置空）。失败时抛出，由页面 catch 提示。
   */
  const view = useCallback(
    async (taskId: string): Promise<LLMTaskDetail> => {
      clearTimer();
      taskIdRef.current = null; // 停止跟随当前任务，仅查看这一条历史
      const detail = await getLLMTask(taskId);
      setTask(detail);
      // 结果区位于页面上方（各类型页 {task && terminal} 容器 id=eval-result），
      // 历史表在页面底部，点击后平滑滚到结果区，避免误以为没反应。
      window.setTimeout(() => {
        const el = document.getElementById('eval-result');
        if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }, 60);
      return detail;
    },
    [clearTimer],
  );

  // 卸载清理定时器
  useEffect(() => clearTimer, [clearTimer]);

  return { task, submitting, submitError, start, refresh, cancel, reset, view };
}
