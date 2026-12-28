import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Table, Tooltip } from 'antd';
import type { ColumnsType, TableProps } from 'antd/es/table';
import { Resizable } from 'react-resizable';

/**
 * 可伸缩表格：
 * - 列宽拖拽调整（表头右侧拖条），宽度保存到 localStorage（storageKey 记忆）；
 * - 表格始终填满容器宽度、不溢出画布（tableLayout=fixed + scroll.x=100%，过宽时在表格内部滚动）；
 * - 行高由内容自适应（不固定）；
 * - ellipsis 列悬停 Tooltip 查看完整值。
 * 用法完全兼容 antd <Table>，仅多一个 storageKey。
 */

const DEFAULT_MIN_WIDTH = 60;
const DEFAULT_MAX_WIDTH = 1600;

interface ResizableTitleProps {
  width?: number;
  maxWidth?: number;
  onResize: (e: React.SyntheticEvent, data: { size: { width: number } }) => void;
  children?: React.ReactNode;
}

function ResizableTitle(props: ResizableTitleProps) {
  const { width = 120, maxWidth = DEFAULT_MAX_WIDTH, onResize, children, ...rest } = props;
  if (!onResize) {
    return <th {...rest}>{children}</th>;
  }
  return (
    <Resizable
      width={width}
      height={0}
      minConstraints={[DEFAULT_MIN_WIDTH, 0]}
      maxConstraints={[maxWidth, 0]}
      onResize={onResize}
      draggableOpts={{ enableUserSelectHack: false }}
      handle={
        <span
          className="windeye-resize-handle"
          onClick={(e) => e.stopPropagation()}
          style={{
            position: 'absolute',
            top: 0,
            right: -5,
            bottom: 0,
            width: 10,
            zIndex: 1,
            cursor: 'col-resize',
          }}
        />
      }
    >
      <th {...rest}>{children}</th>
    </Resizable>
  );
}

export interface ResizableTableProps<T extends object> extends TableProps<T> {
  /** localStorage 键（如 watchlist-blacklist），用于列宽记忆；不传则不记忆 */
  storageKey?: string;
}

const WIDTH_KEY_PREFIX = 'windeye-table-width:';

function loadWidths(storageKey: string): Record<string, number> {
  try {
    const raw = localStorage.getItem(WIDTH_KEY_PREFIX + storageKey);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? parsed : {};
  } catch {
    return {};
  }
}

function saveWidths(storageKey: string, widths: Record<string, number>) {
  try {
    localStorage.setItem(WIDTH_KEY_PREFIX + storageKey, JSON.stringify(widths));
  } catch {
    // 忽略存储失败
  }
}

function ResizableTableInner<T extends object>(props: ResizableTableProps<T>) {
  const { storageKey, columns: rawColumns, ...rest } = props;

  // 容器宽度：用于限制单列拖拽最大宽度，保证表格不超出画布
  const wrapRef = useRef<HTMLDivElement>(null);
  const [containerWidth, setContainerWidth] = useState(0);
  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const update = () => setContainerWidth(el.clientWidth);
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // 从 localStorage 恢复列宽，否则用列定义的 width
  const initialWidths = useMemo(() => (storageKey ? loadWidths(storageKey) : {}), [storageKey]);
  const [widths, setWidths] = useState<Record<string, number>>(initialWidths);

  const columns = useMemo(() => {
    const cols = (rawColumns || []) as ColumnsType<T>;
    return cols.map((col: any) => {
      const key = col.dataIndex ? String(Array.isArray(col.dataIndex) ? col.dataIndex.join('.') : col.dataIndex) : col.key;
      const baseWidth = col.width ?? 160;
      const width = key && widths[key] !== undefined ? widths[key] : baseWidth;
      const onResize =
        key !== undefined
          ? (_e: React.SyntheticEvent, data: { size: { width: number } }) => {
              const next = { ...widths, [key]: Math.max(DEFAULT_MIN_WIDTH, data.size.width) };
              setWidths(next);
              if (storageKey) saveWidths(storageKey, next);
            }
          : undefined;
      // 长文本列：自定义 Tooltip（显示完整值）
      const showEllipsis = col.ellipsis;
      return {
        ...col,
        width,
        ellipsis: showEllipsis ? { showTitle: false } : undefined,
        render: showEllipsis
          ? (v: any, row: T, idx: number) => {
              const node = col.render ? col.render(v, row, idx) : (v === null || v === undefined || v === '' ? '-' : String(v));
              const text = typeof node === 'string' ? node : undefined;
              return text && text.length > 0 ? <Tooltip title={text} placement="topLeft">{node}</Tooltip> : node;
            }
          : col.render,
        title: col.title,
        _resizable: { onResize, width },
      } as any;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rawColumns, widths, storageKey]);

  // 单列拖拽最大宽度：不超过当前容器宽度（留出其他列最小空间），避免溢出画布
  const maxColWidth = useMemo(
    () =>
      Math.max(
        DEFAULT_MIN_WIDTH,
        Math.min(DEFAULT_MAX_WIDTH, containerWidth ? Math.max(containerWidth - 200, DEFAULT_MIN_WIDTH) : DEFAULT_MAX_WIDTH),
      ),
    [containerWidth],
  );

  // 注入可拖拽表头
  const mergedColumns = useMemo(
    () =>
      columns.map((col: any) => {
        const { _resizable, ...restCol } = col;
        return {
          ...restCol,
          title: (
            <ResizableTitle
              width={_resizable?.width ?? restCol.width ?? 160}
              maxWidth={maxColWidth}
              onResize={_resizable?.onResize}
            >
              {restCol.title}
            </ResizableTitle>
          ),
        };
      }),
    [columns, maxColWidth],
  );

  return (
    <div ref={wrapRef} style={{ width: '100%' }}>
      <Table<T>
        {...(rest as TableProps<T>)}
        columns={mergedColumns}
        tableLayout="fixed"
        scroll={{
          ...(rest.scroll as object),
          x: (rest.scroll as any)?.x ?? '100%',
        }}
      />
    </div>
  );
}

/** antd Table 完全兼容的可伸缩表格（泛型透传） */
const ResizableTable = ResizableTableInner as <T extends object>(
  props: ResizableTableProps<T>,
) => React.ReactElement;

export default ResizableTable;
