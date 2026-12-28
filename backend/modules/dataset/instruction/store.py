"""样本存储 — SQLite（sqlite3 stdlib + WAL）.

库文件：``backend/data/instruction_sets/instructions.db``
- samples：四域同表，``domain`` 字段区分（news_sentiment / risk_event /
  research_advisory / regulation），UNIQUE(domain, instruction, input, output) 去重
- processed_chunks：断点续跑（source=文件 relPath，对应原脚本 source::chunkIndex 键）

移植自 IntelliData-Forge lib/db.ts 的 samples 唯一索引语义。
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

# 本文件位于 backend/modules/dataset/instruction/
DB_PATH = Path(__file__).resolve().parents[3] / "data" / "instruction_sets" / "instructions.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  domain TEXT NOT NULL,
  instruction TEXT NOT NULL DEFAULT '',
  input TEXT NOT NULL DEFAULT '',
  output TEXT NOT NULL DEFAULT '',
  metadata TEXT NOT NULL DEFAULT '{}',
  created_at INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_samples_unique
  ON samples (domain, instruction, input, output);
CREATE INDEX IF NOT EXISTS idx_samples_domain ON samples (domain);
CREATE INDEX IF NOT EXISTS idx_samples_created ON samples (created_at DESC);

CREATE TABLE IF NOT EXISTS processed_chunks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  domain TEXT NOT NULL,
  source TEXT NOT NULL,
  chunk_index INTEGER NOT NULL,
  task_id TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  UNIQUE (domain, source, chunk_index)
);
"""

_conn: sqlite3.Connection | None = None
_lock = threading.Lock()


def _get_conn() -> sqlite3.Connection:
    global _conn
    with _lock:
        if _conn is None:
            DB_PATH.parent.mkdir(parents=True, exist_ok=True)
            _conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
            _conn.row_factory = sqlite3.Row
            _conn.execute("PRAGMA journal_mode=WAL")
            _conn.execute("PRAGMA busy_timeout=5000")
            _conn.executescript(_SCHEMA)
            _conn.commit()
        return _conn


def _row_to_sample(row: sqlite3.Row) -> dict:
    try:
        metadata = json.loads(row["metadata"] or "{}")
        if not isinstance(metadata, dict):
            metadata = {}
    except json.JSONDecodeError:
        metadata = {}
    return {
        "id": row["id"],
        "domain": row["domain"],
        "instruction": row["instruction"],
        "input": row["input"],
        "output": row["output"],
        "metadata": metadata,
        "type": metadata.get("type", ""),
        "source": metadata.get("source", ""),
        "criticScore": (metadata.get("criticScore") or {}).get("overallQuality")
        if isinstance(metadata.get("criticScore"), dict) else None,
        "createdAt": row["created_at"],
    }


# ── samples CRUD ────────────────────────────────────────────────────────

def insert_sample(domain: str, instruction: str, input_text: str, output_text: str,
                  metadata: dict) -> int | None:
    """插入样本（UNIQUE 冲突忽略）。返回新 id；重复返回 None。"""
    conn = _get_conn()
    with _lock:
        try:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO samples (domain, instruction, input, output, metadata, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (domain, instruction, input_text, output_text,
                 json.dumps(metadata, ensure_ascii=False), int(time.time())),
            )
            conn.commit()
            return cursor.lastrowid if cursor.rowcount > 0 else None
        except sqlite3.Error:
            conn.rollback()
            raise


def list_samples(domain: str | None = None, q: str = "", sample_type: str | None = None,
                 page: int = 1, page_size: int = 20) -> dict:
    """分页搜索：域过滤 + 关键词 LIKE + 类型（metadata.type）过滤。"""
    conn = _get_conn()
    conditions: list[str] = []
    params: list[object] = []
    if domain:
        conditions.append("domain = ?")
        params.append(domain)
    if q:
        conditions.append("(instruction LIKE ? OR input LIKE ? OR output LIKE ?)")
        like = f"%{q}%"
        params.extend([like, like, like])
    if sample_type:
        conditions.append("json_extract(metadata, '$.type') = ?")
        params.append(sample_type)

    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    with _lock:
        total = conn.execute(f"SELECT COUNT(*) FROM samples{where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM samples{where} ORDER BY id DESC LIMIT ? OFFSET ?",
            [*params, page_size, (page - 1) * page_size],
        ).fetchall()
    return {"total": total, "page": page, "pageSize": page_size,
            "items": [_row_to_sample(r) for r in rows]}


def get_sample(sample_id: int) -> dict | None:
    conn = _get_conn()
    with _lock:
        row = conn.execute("SELECT * FROM samples WHERE id = ?", (sample_id,)).fetchone()
    return _row_to_sample(row) if row else None


def update_sample(sample_id: int, instruction: str | None = None, input_text: str | None = None,
                  output_text: str | None = None, metadata: dict | None = None) -> bool:
    conn = _get_conn()
    sets: list[str] = []
    params: list[object] = []
    if instruction is not None:
        sets.append("instruction = ?")
        params.append(instruction)
    if input_text is not None:
        sets.append("input = ?")
        params.append(input_text)
    if output_text is not None:
        sets.append("output = ?")
        params.append(output_text)
    if metadata is not None:
        sets.append("metadata = ?")
        params.append(json.dumps(metadata, ensure_ascii=False))
    if not sets:
        return False
    with _lock:
        try:
            cursor = conn.execute(
                f"UPDATE samples SET {' , '.join(sets)} WHERE id = ?", [*params, sample_id]
            )
            conn.commit()
            return cursor.rowcount > 0
        except sqlite3.Error:
            conn.rollback()
            raise


def delete_sample(sample_id: int) -> bool:
    conn = _get_conn()
    with _lock:
        cursor = conn.execute("DELETE FROM samples WHERE id = ?", (sample_id,))
        conn.commit()
        return cursor.rowcount > 0


def delete_samples_by_domain(domain: str) -> int:
    conn = _get_conn()
    with _lock:
        cursor = conn.execute("DELETE FROM samples WHERE domain = ?", (domain,))
        conn.commit()
        return cursor.rowcount


def import_samples(domain: str, rows: list[dict]) -> dict:
    """批量导入（instruction/input/output + 可选 metadata）。重复样本跳过。"""
    inserted, skipped, invalid = 0, 0, 0
    for row in rows:
        instruction = str(row.get("instruction") or "").strip()
        output = str(row.get("output") or "").strip()
        if not instruction or not output:
            invalid += 1
            continue
        metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        sample_id = insert_sample(
            domain, instruction, str(row.get("input") or ""), output, metadata
        )
        if sample_id is not None:
            inserted += 1
        else:
            skipped += 1
    return {"inserted": inserted, "skipped": skipped, "invalid": invalid}


def bulk_insert_samples(
    domain: str, rows: list[tuple[str, str, str, dict]], batch_size: int = 50000
) -> tuple[int, int, int]:
    """大批量插入（单事务 + executemany + 临时 synchronous=OFF）。

    供离线导入脚本调用：HTTP 导入口子逐条 commit，百万级会跑几小时；
    本函数整批一个事务、一次 commit，2M 条预计分钟级。

    args:
        rows: list of (instruction, input, output, metadata_dict)
    returns:
        (inserted, skipped, invalid)
        - invalid: instruction 或 output 为空
        - skipped: UNIQUE(domain,instruction,input,output) 冲突被 IGNORE
    """
    conn = _get_conn()
    now = int(time.time())
    prepared: list[tuple] = []
    invalid = 0
    for instruction, input_text, output, metadata in rows:
        instruction = (instruction or "").strip()
        output = (output or "").strip()
        if not instruction or not output:
            invalid += 1
            continue
        prepared.append((
            domain, instruction, str(input_text or ""), output,
            json.dumps(metadata, ensure_ascii=False), now,
        ))
    if not prepared:
        return 0, 0, invalid
    with _lock:
        # 单事务内 INSERT OR IGNORE executemany；临时提速：关 synchronous +
        # 大页缓存（默认 2MB 对大表 UNIQUE 索引随机插入太慢），结束恢复
        conn.execute("PRAGMA synchronous=OFF")
        conn.execute("PRAGMA cache_size=-524288")  # 512MB
        try:
            conn.execute("BEGIN")
            cur = conn.executemany(
                "INSERT OR IGNORE INTO samples "
                "(domain, instruction, input, output, metadata, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                prepared,
            )
            conn.commit()
            inserted = int(cur.rowcount or 0)
            skipped = len(prepared) - inserted
            return inserted, skipped, invalid
        except sqlite3.Error:
            conn.rollback()
            raise
        finally:
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA cache_size=-2000")


def export_samples(domain: str | None = None) -> list[dict]:
    conn = _get_conn()
    with _lock:
        if domain:
            rows = conn.execute(
                "SELECT * FROM samples WHERE domain = ? ORDER BY id", (domain,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM samples ORDER BY id").fetchall()
    return [_row_to_sample(r) for r in rows]


def stats_by_domain() -> dict[str, dict]:
    """按域统计：总数 + original/augmented 占比 + 平均 Critic 分。"""
    conn = _get_conn()
    with _lock:
        rows = conn.execute(
            "SELECT domain, json_extract(metadata, '$.type') AS type, COUNT(*) AS n FROM samples "
            "GROUP BY domain, type"
        ).fetchall()
        total_rows = conn.execute(
            "SELECT domain, COUNT(*) AS n FROM samples GROUP BY domain"
        ).fetchall()
    stats: dict[str, dict] = {}
    for row in total_rows:
        stats[row["domain"]] = {"total": row["n"], "original": 0, "augmented": 0}
    for row in rows:
        entry = stats.setdefault(row["domain"], {"total": 0, "original": 0, "augmented": 0})
        if row["type"] == "original":
            entry["original"] += row["n"]
        else:
            entry["augmented"] += row["n"]
    return stats


# ── processed_chunks（断点续跑） ─────────────────────────────────────────

def get_processed_chunk_keys(domain: str) -> set[tuple[str, int]]:
    conn = _get_conn()
    with _lock:
        rows = conn.execute(
            "SELECT source, chunk_index FROM processed_chunks WHERE domain = ?", (domain,)
        ).fetchall()
    return {(r["source"], r["chunk_index"]) for r in rows}


def add_processed_chunks(domain: str, entries: list[tuple[str, int]], task_id: str) -> int:
    conn = _get_conn()
    now = int(time.time())
    with _lock:
        try:
            cursor = conn.executemany(
                "INSERT OR IGNORE INTO processed_chunks (domain, source, chunk_index, task_id, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                [(domain, source, idx, task_id, now) for source, idx in entries],
            )
            conn.commit()
            return cursor.rowcount or 0
        except sqlite3.Error:
            conn.rollback()
            raise
