"""白名单数据对齐一次性迁移（Plan B）。

目标：让 wl_listing_info / wl_company_basic / whitelist 三表以「企业内码 inner_code」为主键对齐：
  1. 归一 inner_code 格式（去掉数值列 str(float) 产生的 ".0" 后缀）；
  2. wl_listing_info 回填 company_name（inner_code → basic.企业名称）；
  3. whitelist 回填 inner_code（subject_name → basic.inner_code）；
  4. 清理测试软删除记录（白名单导入测试A/B）；
  5. whitelist 回填 stock_code（仅单一证券的公司）；
  6. 给 whitelist.inner_code 建唯一索引（若已有重复则跳过并告警）。

幂等：可重复执行。
运行：backend/venv/Scripts/python.exe scripts/migrate_whitelist_inner_code.py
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
    await add_column(cur, "whitelist", "inner_code",
                     "`inner_code` VARCHAR(64) NULL COMMENT '企业内码（上市公司主键）'")
    await add_column(cur, "whitelist", "stock_code",
                     "`stock_code` VARCHAR(16) NULL COMMENT '证券代码（单一证券时回填）'")
    await add_column(cur, "wl_listing_info", "company_name",
                     "`company_name` VARCHAR(255) NULL COMMENT '企业名称（由内码关联回填）'")

    print("== 2. 归一 inner_code（去 .0） ==")
    for table in ("wl_company_basic", "wl_listing_info"):
        await cur.execute(
            f"UPDATE `{table}` SET inner_code = SUBSTRING(inner_code, 1, CHAR_LENGTH(inner_code) - 2) "
            f"WHERE inner_code LIKE '%.0'"
        )
        print(f"  {table} 更新行数: {cur.rowcount}")

    print("== 3. 回填 wl_listing_info.company_name ==")
    await cur.execute(
        "UPDATE wl_listing_info l "
        "JOIN wl_company_basic b ON b.inner_code = l.inner_code "
        "SET l.company_name = b.subject_name "
        "WHERE l.company_name IS NULL OR l.company_name = ''"
    )
    print(f"  回填行数: {cur.rowcount}")

    print("== 4. 回填 whitelist.inner_code ==")
    await cur.execute(
        "UPDATE whitelist w "
        "JOIN wl_company_basic b ON b.subject_name = w.subject_name "
        "SET w.inner_code = b.inner_code "
        "WHERE w.inner_code IS NULL OR w.inner_code = ''"
    )
    print(f"  回填行数: {cur.rowcount}")

    print("== 5. 清理测试软删除记录 ==")
    await cur.execute(
        "DELETE FROM whitelist WHERE status = 0 AND subject_name LIKE '白名单导入测试%'"
    )
    print(f"  删除行数: {cur.rowcount}")

    print("== 6. 回填 whitelist.stock_code（单一证券的公司） ==")
    await cur.execute(
        "UPDATE whitelist w "
        "JOIN ("
        "  SELECT inner_code, MIN(stock_code) sc, COUNT(DISTINCT stock_code) cnt "
        "  FROM wl_listing_info WHERE inner_code IS NOT NULL AND inner_code != '' "
        "  GROUP BY inner_code HAVING cnt = 1"
        ") s ON s.inner_code = w.inner_code "
        "SET w.stock_code = s.sc"
    )
    print(f"  回填行数: {cur.rowcount}")

    print("== 7. 唯一索引 ==")
    await cur.execute(
        "SELECT inner_code, COUNT(*) c FROM whitelist "
        "WHERE inner_code IS NOT NULL AND inner_code != '' GROUP BY inner_code HAVING c > 1"
    )
    dups = await cur.fetchall()
    if dups:
        print(f"  ⚠ 存在重复 inner_code（{len(dups)} 组），跳过唯一索引：{dups[:5]}")
    else:
        if await index_exists(cur, "whitelist", "idx_wl_inner_code"):
            print("  唯一索引 idx_wl_inner_code 已存在，跳过")
        else:
            await cur.execute(
                "CREATE UNIQUE INDEX idx_wl_inner_code ON whitelist (inner_code)"
            )
            print("  + 已创建唯一索引 idx_wl_inner_code")

    print("== 结果汇总 ==")
    async def cnt(sql):
        await cur.execute(sql)
        return (await cur.fetchone())[0]

    print(f"  whitelist 总数: {await cnt('SELECT COUNT(*) FROM whitelist')}")
    print(f"  whitelist 生效: {await cnt('SELECT COUNT(*) FROM whitelist WHERE status=1')}")
    print(f"  whitelist 有 inner_code: {await cnt('SELECT COUNT(*) FROM whitelist WHERE inner_code IS NOT NULL AND inner_code != \"\"')}")
    print(f"  whitelist 有 stock_code: {await cnt('SELECT COUNT(*) FROM whitelist WHERE stock_code IS NOT NULL AND stock_code != \"\"')}")
    print(f"  wl_listing_info 有 company_name: {await cnt('SELECT COUNT(*) FROM wl_listing_info WHERE company_name IS NOT NULL AND company_name != \"\"')}")
    print(f"  inner_code 残留 .0: {await cnt('SELECT COUNT(*) FROM wl_company_basic WHERE inner_code LIKE \"%.0\"') + await cnt('SELECT COUNT(*) FROM wl_listing_info WHERE inner_code LIKE \"%.0\"')}")

    await cur.close()
    conn.close()
    print("DONE")


if __name__ == "__main__":
    asyncio.run(main())
