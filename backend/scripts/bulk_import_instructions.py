"""离线批量导入指令集到 instructions.db（2M 级 JSON 数组专用）.

HTTP 导入口子（POST /instruction/samples/import）把整段 JSONL/CSV 当字符串塞
body 且 store.import_samples 逐条 commit，百万级会爆内存/跑几小时。
本脚本绕开 HTTP 层，直连 SQLite，用单事务 + executemany + 临时 synchronous=OFF
灌库，2M 条预计分钟~十几分钟。

输入：一个顶层 JSON 数组文件 [{...}, {...}, ...]，每条对象含
instruction / input / output（其余字段保留进 metadata.extra，不丢数据）。

用法（在 backend/ 下）:
    venv/Scripts/python.exe -m scripts.bulk_import_instructions \
        --domain risk_event --file path/to/records.json

    # 内存够（≥ 文件 3 倍）时用整文件 json.loads，比流式快约 5×
    venv/Scripts/python.exe -m scripts.bulk_import_instructions \
        --domain risk_event --file path/to/records.json --mode mem

    # 先导 N 条试跑
    venv/Scripts/python.exe -m scripts.bulk_import_instructions \
        --domain risk_event --file path/to/records.json --max 1000
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

# 让 `from modules...` 在直接 `python scripts/xxx` 时也能解析
_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from modules.dataset.collection.domains import DOMAINS  # noqa: E402
from modules.dataset.instruction import store  # noqa: E402


def _detect_format(path: Path) -> str:
    """按首非空白字节判定文件格式：'[' → 顶层数组；'{' → JSONL（一行一条）。"""
    with open(path, "rb") as f:
        while True:
            b = f.read(4096)
            if not b:
                sys.exit("文件为空")
            for ch in b:
                if ch in b" \t\r\n":
                    continue
                return "array" if ch == ord("[") else "jsonl"
    return "array"


def _iter_stream(path: Path):
    """ijson 流式逐元素产出 dict（低内存，默认模式）。"""
    import ijson  # 延迟导入：脚本纯 Python 环境也能跑
    with open(path, "rb") as f:
        try:
            yield from ijson.items(f, "item")
        except ijson.IncompleteJSONError as exc:
            sys.exit(f"JSON 解析中断（文件可能截断）: {exc}")


def _iter_jsonl(path: Path):
    """JSONL 逐行流式产出 dict（一行一个完整 JSON 对象，低内存）。"""
    bad = 0
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip().rstrip(",")
            if not line or line.startswith("//"):
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                bad += 1
                if bad <= 3:
                    print(f"  [warn] 第 {lineno} 行 JSON 解析失败，已跳过", flush=True)
                elif bad == 4:
                    print("  [warn] 后续解析失败行不再逐条提示", flush=True)
    if bad:
        print(f"  [warn] 共 {bad} 行解析失败被跳过", flush=True)


def _iter_memload(path: Path):
    """整文件 json.loads 后逐条产出（快，内存 ≈ 文件 3×）。"""
    with open(path, "rb") as f:
        try:
            arr = json.loads(f.read().decode("utf-8", errors="replace"))
        except json.JSONDecodeError as exc:
            sys.exit(f"JSON 解析失败: {exc}")
    if not isinstance(arr, list):
        sys.exit(f"顶层不是 JSON 数组: {type(arr).__name__}")
    yield from arr


def _extract(row) -> tuple[str, str, str, dict] | None:
    """从原始对象取 (instruction, input, output, metadata)。
    instruction/output 必填且非空，否则返回 None（记 invalid）。
    记录自带的 metadata（source/type/cognitiveDepth 等）原样保留，不覆盖；
    其余顶层字段塞 metadata.extra 兜底（通常为空）。"""
    if not isinstance(row, dict):
        return None
    instruction = str(row.get("instruction") or "").strip()
    input_text = str(row.get("input") or "")
    output = str(row.get("output") or "").strip()
    if not instruction or not output:
        return None
    md = row.get("metadata")
    metadata = dict(md) if isinstance(md, dict) else {}
    extra = {
        k: v for k, v in row.items()
        if k not in ("instruction", "input", "output", "metadata")
    }
    if extra:
        metadata.setdefault("extra", extra)
    metadata.setdefault("importedVia", "bulk_import")
    return instruction, input_text, output, metadata


def main() -> int:
    ap = argparse.ArgumentParser(description="批量导入指令集到 instructions.db")
    ap.add_argument("--domain", required=True,
                    help=f"目标域之一: {', '.join(sorted(DOMAINS))}")
    ap.add_argument("--file", required=True, help="顶层 JSON 数组文件路径")
    ap.add_argument("--mode", choices=["stream", "mem"], default="stream",
                    help="stream=ijson 流式（低内存，默认）; mem=整文件 json.loads（快，吃内存）")
    ap.add_argument("--batch-size", type=int, default=50000, help="每批 executemany 行数")
    ap.add_argument("--max", type=int, default=0, help="最多导入 N 条（0=全部，试跑用）")
    args = ap.parse_args()

    if args.domain not in DOMAINS:
        sys.exit(f"未知域 '{args.domain}'，可选: {', '.join(sorted(DOMAINS))}")

    path = Path(args.file)
    if not path.is_file():
        sys.exit(f"文件不存在: {path}")

    fmt = _detect_format(path)
    if fmt == "jsonl":
        iterator = _iter_jsonl(path)
    else:
        iterator = _iter_memload(path) if args.mode == "mem" else _iter_stream(path)

    total = inserted = skipped = invalid = 0
    batch: list[tuple[str, str, str, dict]] = []
    start = time.time()
    last_report = start

    print(f"[bulk_import] domain={args.domain} file={path} format={fmt} "
          f"mode={args.mode} batch_size={args.batch_size}"
          + (f" max={args.max}" if args.max else ""), flush=True)

    def flush_batch() -> None:
        nonlocal inserted, skipped, invalid, batch
        if not batch:
            return
        ins, skp, inv = store.bulk_insert_samples(args.domain, batch, args.batch_size)
        inserted += ins
        skipped += skp
        invalid += inv
        batch.clear()

    try:
        for row in iterator:
            if args.max and total >= args.max:
                break
            total += 1
            rec = _extract(row)
            if rec is None:
                invalid += 1
            else:
                batch.append(rec)
            if len(batch) >= args.batch_size:
                flush_batch()
            now = time.time()
            if now - last_report >= 3:
                rate = total / (now - start) if now > start else 0
                print(f"  已读 {total:>10} | 入库 {inserted:>10} | 跳过 {skipped:>8} "
                      f"| 无效 {invalid:>7} | {rate:,.0f} 条/秒", flush=True)
                last_report = now
        flush_batch()
    finally:
        if iterator:
            close = getattr(iterator, "close", None)
            if callable(close):
                close()

    elapsed = time.time() - start
    rate = total / elapsed if elapsed else 0
    print(f"[bulk_import] 完成: 读取 {total} | 入库 {inserted} | 跳过(重复) {skipped} "
          f"| 无效 {invalid} | 耗时 {elapsed:.1f}s | {rate:,.0f} 条/秒", flush=True)

    # 落库后核对
    stats = store.stats_by_domain()
    dom_stats = stats.get(args.domain, {})
    print(f"[bulk_import] {args.domain} 当前库内样本数: {dom_stats.get('total', '?')}",
          flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
