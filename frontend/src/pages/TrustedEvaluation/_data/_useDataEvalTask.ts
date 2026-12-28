import { useCallback, useEffect, useRef, useState } from 'react';
import type { DataEvalStatus, DataEvalTaskDetail } from '@/services/trusted-evaluation/dataEval';
import { cancelEvalTask, getEvalTask, isTerminalStatus, submitEvalTask } from '@/services/trusted-evaluation/dataEval';

const POLL_MS = 2000;

export function useDataEvalTask(anchorId = 'data-eval-result') {
  const [task, setTask] = useState<DataEvalTaskDetail | null>(null);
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

  const pollOnce = useCallback(async () => {
    const tid = taskIdRef.current;
    if (!tid) return;
    try {
      const detail = await getEvalTask(tid);
      setTask(detail);
      if (isTerminalStatus(detail.status as DataEvalStatus)) {
        clearTimer();
      }
    } catch {
    }
  }, [clearTimer]);

  const start = useCallback(
    async (opts: { evalDim: string; params: Record<string, unknown>; files: Record<string, File> }) => {
      setSubmitting(true);
      setSubmitError(undefined);
      clearTimer();
      try {
        const res = await submitEvalTask(opts);
        taskIdRef.current = res.task_id;
        setTask({
          task_id: res.task_id,
          eval_dim: opts.evalDim,
          status: 'queued',
          created_at: '',
          started_at: '',
          finished_at: '',
          progress: { stage: '已提交', done: 0, total: 0 },
        });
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

  const cancel = useCallback(async () => {
    const tid = taskIdRef.current;
    if (!tid) return;
    try {
      await cancelEvalTask(tid);
    } finally {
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
   * 进程重启前都可回看。失败时抛出，由页面 catch 提示。
   */
  const view = useCallback(
    async (taskId: string): Promise<DataEvalTaskDetail> => {
      clearTimer();
      taskIdRef.current = null;
      const detail = await getEvalTask(taskId);
      setTask(detail);
      window.setTimeout(() => {
        const el = document.getElementById(anchorId);
        if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }, 60);
      return detail;
    },
    [clearTimer, anchorId],
  );

  useEffect(() => clearTimer, [clearTimer]);

  return { task, submitting, submitError, start, cancel, reset, view };
}
