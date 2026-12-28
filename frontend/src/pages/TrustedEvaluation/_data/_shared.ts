export const LEVEL_COLOR = {
  green: '#2e9e5b',
  yellow: '#e6a23c',
  red: '#d9534f',
} as const;

export function levelColor(level?: string | null): string {
  if (!level) return LEVEL_COLOR.green;
  if (level.includes('无显著')) return LEVEL_COLOR.green;
  if (level.includes('显著')) return LEVEL_COLOR.red;
  if (level.includes('轻微')) return LEVEL_COLOR.yellow;
  return LEVEL_COLOR.green;
}

export function fmt(v: unknown, digits = 4): string {
  if (v === null || v === undefined || v === '') return '—';
  const n = Number(v);
  if (Number.isNaN(n)) return '—';
  return Number.isInteger(n) ? String(n) : n.toFixed(digits);
}

/** CSV 文本 → 首行列名 + 最多 n 行预览数组。 */
export function parseCsvPreview(text: string, n = 20): { columns: string[]; rows: string[][] } {
  const lines = text.split(/\r?\n/).filter((l) => l.trim().length > 0);
  if (lines.length === 0) return { columns: [], rows: [] };
  const splitLine = (line: string): string[] => {
    return line.split(',').map((c) => c.trim().replace(/^"(.*)"$/, '$1'));
  };
  const columns = splitLine(lines[0]);
  const rows = lines.slice(1, 1 + n).map(splitLine);
  return { columns, rows };
}


export const TASK_COLOR = {
  ok: LEVEL_COLOR.green,
  warn: LEVEL_COLOR.yellow,
  bad: LEVEL_COLOR.red,
  info: '#1677ff',
  gray: '#8c8c8c',
} as const;

const TASK_STATUS_META: Record<string, { label: string; color: string }> = {
  queued: { label: '排队中', color: TASK_COLOR.gray },
  running: { label: '运行中', color: TASK_COLOR.info },
  completed: { label: '已完成', color: TASK_COLOR.ok },
  failed: { label: '失败', color: TASK_COLOR.bad },
  cancelled: { label: '已取消', color: TASK_COLOR.gray },
};

export function statusMeta(status?: string): { label: string; color: string } {
  return (status && TASK_STATUS_META[status]) || { label: status || '—', color: TASK_COLOR.gray };
}

export const LLM_SKIP_NOTE = '通用偏离扫描无命中或偏离未达送审阈值，未发起 LLM 裁决';

export function fmtTime(iso?: string): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const pad = (x: number) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}
