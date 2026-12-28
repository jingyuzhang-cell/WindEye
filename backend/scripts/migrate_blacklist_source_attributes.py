"""黑名单来源属性快照字段迁移（协同监管风险主体全属性导入）。

目标：给 blacklist 增加 `source_attributes` JSON 列，用于保存协同监管分析产出的
风险主体全部属性（图谱节点属性 + 分析信号），供黑名单详情展示。

幂等：可重复执行（列已存在则跳过）。
运行：backend/venv/Scripts/python.exe scripts/migrate_blacklist_source_attributes.py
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

TABLE = "blacklist"
COLUMN = "source_attributes"
DDL = (
    "`source_attributes` JSON NULL "
    "COMMENT '来源属性快照（协同监管分析/图谱节点属性）' AFTER `evidence_summary`"
)


def load_cfg() -> dict[str, str]:
    cfg: dict[str, str] = {}
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        cfg[k.strip()] = v.strip()
    return cfg


async def main() -> None:
    cfg = load_cfg()
    conn = await asyncmy.connect(
        host=cfg.get("MYSQL_HOST", "localhost"),
        port=int(cfg.get("MYSQL_PORT", "3306")),
        user=cfg.get("MYSQL_USER", "windeye"),
        password=cfg.get("MYSQL_PASSWORD", ""),
        db=cfg.get("MYSQL_DATABASE", "windeye"),
        charset="utf8mb4",
    )
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT 1 FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s",
                (TABLE, COLUMN),
            )
            exists = await cur.fetchone() is not None
            if exists:
                print(f"已存在，跳过：{TABLE}.{COLUMN}")
            else:
                await cur.execute(f"ALTER TABLE `{TABLE}` ADD COLUMN {DDL}")
                await conn.commit()
                print(f"已新增列：{TABLE}.{COLUMN}")
    finally:
        conn.close()


if __name__ == "__main__":
    asyncio.run(main())
