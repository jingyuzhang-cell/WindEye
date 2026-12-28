"""补齐 governance_analysis 缺失列（task_id / subgraph_ref / subgraph_hash）。幂等。"""

import asyncio
import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import asyncmy  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parents[1]


def load_cfg() -> dict[str, str]:
    cfg: dict[str, str] = {}
    for line in (BACKEND_DIR / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        cfg[k.strip()] = v.strip()
    return cfg


COLUMNS = {
    "task_id": "ADD COLUMN task_id BIGINT NULL COMMENT '关联监管任务 ID'",
    "subgraph_ref": "ADD COLUMN subgraph_ref VARCHAR(255) NULL COMMENT '证据子图快照 key'",
    "subgraph_hash": "ADD COLUMN subgraph_hash VARCHAR(64) NULL COMMENT '证据子图指纹'",
    "evidence_package": "ADD COLUMN evidence_package JSON NULL COMMENT '证据包摘要'",
    "community_result": "ADD COLUMN community_result JSON NULL COMMENT '群体发现结果'",
    "transmission_result": "ADD COLUMN transmission_result JSON NULL COMMENT '风险传导结果'",
}


async def main() -> None:
    cfg = load_cfg()
    conn = await asyncmy.connect(
        host=cfg["MYSQL_HOST"], port=int(cfg["MYSQL_PORT"]),
        user=cfg["MYSQL_USER"], password=cfg["MYSQL_PASSWORD"],
        db=cfg["MYSQL_DATABASE"], autocommit=True,
    )
    cur = conn.cursor()
    for col, ddl in COLUMNS.items():
        await cur.execute(
            "SELECT 1 FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'governance_analysis' "
            "AND COLUMN_NAME = %s",
            (col,),
        )
        if await cur.fetchone():
            print(f"{col}: exists")
        else:
            await cur.execute(f"ALTER TABLE governance_analysis {ddl}")
            print(f"{col}: added")
    conn.close()
    print("done")


if __name__ == "__main__":
    asyncio.run(main())
