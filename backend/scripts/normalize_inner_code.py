"""历史数据内码归一脚本（wl_shareholder / wl_listing_info / wl_company_basic）。

背景：
    wl_shareholder 早期导入把数值型「企业内码」存成了 "241717.0" 文本，
    而 wl_company_basic / whitelist 为 "241717"，导致按 inner_code 关联时匹配不到。

本脚本把三张表里形如 "<digits>.0" 的 inner_code 归一为 "<digits>"，与
modules.governance.list_import.service._map_row 的入库规则保持一致。

用法：
    # 预演（默认，不写库，只统计）
    python -m scripts.normalize_inner_code

    # 实际执行
    python -m scripts.normalize_inner_code --apply

说明：
    - 幂等：重复执行无副作用（归一后不再匹配 '%.0' 且前缀为纯数字）。
    - 仅处理「整数+.0」形态，其他内码（含字母/小数）不动。
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# 与后端 main.py 一致：从 backend/.env 读取数据库配置（缺失时用默认值兜底）
_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
if _ENV_FILE.is_file():
    for line in _ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
os.environ.setdefault("MYSQL_ENABLED", "true")

from sqlalchemy import text  # noqa: E402

from db import get_db  # noqa: E402

TABLES = ("wl_shareholder", "wl_listing_info", "wl_company_basic")

# 只归一「纯数字 + .0」形态，避免误伤 "12.5" 这类真实小数
COUNT_SQL = """
SELECT COUNT(*) FROM {table}
WHERE inner_code LIKE '%.0'
  AND LEFT(inner_code, CHAR_LENGTH(inner_code) - 2) REGEXP '^[0-9]+$'
"""

UPDATE_SQL = """
UPDATE {table}
SET inner_code = LEFT(inner_code, CHAR_LENGTH(inner_code) - 2)
WHERE inner_code LIKE '%.0'
  AND LEFT(inner_code, CHAR_LENGTH(inner_code) - 2) REGEXP '^[0-9]+$'
"""


async def main(apply: bool) -> None:
    db = get_db()
    async with db._session_factory() as session:
        total = 0
        for table in TABLES:
            count = (await session.execute(text(COUNT_SQL.format(table=table)))).scalar_one()
            total += int(count or 0)
            if apply and count:
                await session.execute(text(UPDATE_SQL.format(table=table)))
                await session.commit()
                print(f"[APPLIED] {table}: 归一 {count} 行")
            else:
                print(f"[DRY-RUN] {table}: 待归一 {count} 行")
        print(f"合计：{total} 行" + ("（已写库）" if apply else "（未写库，加 --apply 执行）"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="内码 .0 后缀归一")
    parser.add_argument("--apply", action="store_true", help="实际执行写库（默认仅预演）")
    args = parser.parse_args()
    asyncio.run(main(args.apply))
