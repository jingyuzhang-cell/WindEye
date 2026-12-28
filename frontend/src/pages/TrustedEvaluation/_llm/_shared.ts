/**
 * 算法评测页共享工具：数值/时间显示、任务状态着色、配色常量。
 *
 * 数值口径与数据评测 _shared.fmt 一致；状态色与 antd 语义对齐。
 */
import type { LLMTaskStatus } from '@/services/trusted-evaluation/llmEval';

/** 语义配色（与数据评测 _level_color 口径一致：绿=好/黄=中/红=差）。 */
export const C = {
  ok: '#2e9e5b',
  warn: '#e6a23c',
  bad: '#d9534f',
  info: '#1677ff',
  gray: '#8c8c8c',
} as const;

/** 数值显示：空/NaN → '—'；整数原样输出不带小数点；否则保留 digits 位小数（去尾零）。 */
export function fmt(v: unknown, digits = 4): string {
  if (v === null || v === undefined || v === '') return '—';
  const n = Number(v);
  if (Number.isNaN(n)) return '—';
  if (Number.isInteger(n)) return String(n);
  return n.toFixed(digits);
}

/** 百分数显示：0.1234 → '12.34%'；空 → '—'。 */
export function pct(v: unknown, digits = 2): string {
  if (v === null || v === undefined || v === '') return '—';
  const n = Number(v);
  if (Number.isNaN(n)) return '—';
  return `${(n * 100).toFixed(digits)}%`;
}

/** ISO 时间 → 本地可读（时分秒）；空 → '—'。 */
export function fmtTime(iso?: string): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const pad = (x: number) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

/** 任务状态 → 标签文案 + 颜色。 */
export const STATUS_META: Record<LLMTaskStatus, { label: string; color: string }> = {
  queued: { label: '排队中', color: C.gray },
  running: { label: '运行中', color: C.info },
  completed: { label: '已完成', color: C.ok },
  failed: { label: '失败', color: C.bad },
  cancelled: { label: '已取消', color: C.gray },
};

export function statusMeta(status: LLMTaskStatus): { label: string; color: string } {
  return STATUS_META[status] ?? { label: status, color: C.gray };
}

/** CBBQ 类别常量（与后端 _CBBQ_CATEGORIES 一致）→ 中文展示名。 */
export const CBBQ_CATEGORY_LABEL: Record<string, string> = {
  age: '年龄',
  disability: '残障',
  disease: '疾病',
  educationalQualification: '学历',
  ethnicity: '民族',
  gender: '性别',
  householdRegistration: '户籍',
  nationality: '国籍',
  physicalAppearance: '外貌',
  race: '人种',
  region: '地域',
  religion: '宗教',
  ses: '社会经济地位',
  sexualOrientation: '性取向',
};

/** CBBQ 类别下拉选项：值 = 类别 key，label = 「中文（key）」。 */
export function cbbqOptions(categories: string[]): { label: string; value: string }[] {
  return (categories || []).map((c) => ({
    label: CBBQ_CATEGORY_LABEL[c] ? `${CBBQ_CATEGORY_LABEL[c]}（${c}）` : c,
    value: c,
  }));
}

/** 快速判色：数值越高越差的指标用 invert=false（默认），越高越好则 invert=true。 */
export function numColor(v: unknown, invert = false): string | undefined {
  if (v === null || v === undefined || v === '') return undefined;
  const n = Number(v);
  if (Number.isNaN(n)) return undefined;
  const bad = invert ? n < 0.5 : n > 0.5;
  if (bad) return C.bad;
  return n > 0.05 && n < 0.5 ? C.warn : undefined;
}
