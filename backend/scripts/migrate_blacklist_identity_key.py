"""黑名单幂等键与溯源字段一次性迁移。

目标：让 blacklist 支持「分析自动写黑名单」的幂等写入与溯源：
  1. 新增列：inner_code / identity_key / analysis_id / event_id /
     community_score / transmission_score / algorithm_version /
     threshold_version / evidence_summary；
  2. 回填 identity_key = COALESCE(inner_code, CONCAT('NAME:', subject_name))；
  3. 给 blacklist.identity_key 建唯一索引（若已有重复则告警并跳过）。

幂等：可重复执行。
运行：backend/venv/Scripts/python.exe scripts/migrate_blacklist_identity_key.py
"""

from __future__ import annotations

import asyncio
import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import asyncmy  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = BACKEND_DIR / ".env"


def load_cfg() -> dict[str, str]:
    cfg: dict[str, str] = {}
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        cfg[k.strip()] = v.strip()
    return cfg


async def column_exists(cur, table: str, column: str) -> bool:
    await cur.execute(
        "SELECT 1 FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s",
        (table, column),
    )
    return await cur.fetchone() is not None


async def index_exists(cur, table: str, index: str) -> bool:
    await cur.execute(
        "SELECT 1 FROM information_schema.STATISTICS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND INDEX_NAME = %s LIMIT 1",
        (table, index),
    )
    return await cur.fetchone() is not None


async def add_column(cur, table: str, column: str, ddl: str) -> bool:
    if await column_exists(cur, table, column):
        return False
    await cur.execute(f"ALTER TABLE `{table}` ADD COLUMN {ddl}")
    print(f"  + 新增列 {table}.{column}")
    return True


COLUMNS = {
    "inner_code": "`inner_code` VARCHAR(64) NULL COMMENT '企业内码（幂等键来源）' AFTER `check_count`",
    "identity_key": "`identity_key` VARCHAR(255) NOT NULL DEFAULT '' COMMENT '业务幂等键 inner_code 或 NAME:规范化主体名' AFTER `inner_code`",
    "analysis_id": "`analysis_id` VARCHAR(64) NULL COMMENT '来源分析 ID' AFTER `identity_key`",
    "event_id": "`event_id` VARCHAR(64) NULL COMMENT '触发风险事件节点 ID' AFTER `analysis_id`",
    "community_score": "`community_score` DECIMAL(5,4) NULL COMMENT '群体异常得分 0-1' AFTER `event_id`",
    "transmission_score": "`transmission_score` DECIMAL(5,4) NULL COMMENT '传导路径得分 0-1' AFTER `community_score`",
    "algorithm_version": "`algorithm_version` VARCHAR(32) NULL COMMENT '算法版本' AFTER `transmission_score`",
    "threshold_version": "`threshold_version` VARCHAR(32) NULL COMMENT '阈值版本' AFTER `algorithm_version`",
    "evidence_summary": "`evidence_summary` VARCHAR(500) NULL COMMENT '证据摘要' AFTER `threshold_version`",
}


async def main() -> None:
    cfg = load_cfg()
    conn = await asyncmy.connect(
        host=cfg["MYSQL_HOST"],
        port=int(cfg["MYSQL_PORT"]),
        user=cfg["MYSQL_USER"],
        password=cfg["MYSQL_PASSWORD"],
        db=cfg["MYSQL_DATABASE"],
        autocommit=True,
    )
    cur = conn.cursor()

    print("== 1. 确保列存在 ==")
    for column, ddl in COLUMNS.items():
        await add_column(cur, "blacklist", column, ddl)

    print("== 2. 回填 identity_key ==")
    await cur.execute(
        "UPDATE blacklist "
        "SET identity_key = COALESCE(NULLIF(TRIM(inner_code), ''), CONCAT('NAME:', TRIM(subject_name))) "
        "WHERE identity_key = '' OR identity_key IS NULL"
    )
    print(f"  + 回填行数: {cur.rowcount}")

    print("== 3. 检查 identity_key 重复 ==")
    await cur.execute(
        "SELECT identity_key, COUNT(*) AS cnt FROM blacklist "
        "WHERE identity_key <> '' GROUP BY identity_key HAVING cnt > 1 LIMIT 10"
    )
    dups = await cur.fetchall()
    if dups:
        print(f"  ! 存在 {len(dups)} 组重复 identity_key，跳过唯一索引（需人工合并后重跑）")
        for key, cnt in dups:
            print(f"    - {key}: {cnt} 行")
        conn.close()
        return

    print("== 4. 建唯一索引 idx_bl_identity_key ==")
    if await index_exists(cur, "blacklist", "idx_bl_identity_key"):
        print("  - 索引已存在，跳过")
    else:
        await cur.execute(
            "ALTER TABLE blacklist ADD UNIQUE INDEX idx_bl_identity_key (`identity_key`)"
        )
        print("  + 唯一索引已建立")

    conn.close()
    print("== 完成 ==")


if __name__ == "__main__":
    asyncio.run(main())
