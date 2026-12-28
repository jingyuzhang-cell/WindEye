"""合规评价领域模型一次性迁移（Phase 0）。

目标：
  1. 建 7 张新表（indicator_dimension / indicator_definition / compliance_evaluation /
     indicator_result / rule_match / law_match / evidence_reference）——由 ORM metadata
     create_all 保证与 db/models.py 定义一致；
  2. governance_analysis 增列 task_id / subgraph_ref / subgraph_hash /
     evidence_package / community_result / transmission_result + 索引 idx_ga_task_id；
  3. 从 34 指标引擎（dra_ma/tools/compliance_indicator_engine.py 的 INDICATOR_DEFINITIONS）
     种子 indicator_dimension（3 个一级 + 12 个二级）与 indicator_definition（34 条，version=1）。

幂等：可重复执行；二次运行建表/增列/种子均为全 0。
运行：backend/venv/Scripts/python.exe scripts/migrate_compliance_domain.py
      backend/venv/Scripts/python.exe scripts/migrate_compliance_domain.py --force
         （--force：清空并重灌 indicator_dimension / indicator_definition 种子，用于修正权重后回填）
"""

from __future__ import annotations

import asyncio
import io
import sys
from decimal import Decimal, ROUND_DOWN
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import insert, text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

from db.models import (  # noqa: E402
    Base,
    IndicatorDefinition,
    IndicatorDimension,
)
from dra_ma.tools.compliance_indicator_engine import INDICATOR_DEFINITIONS  # noqa: E402

ENV_FILE = BACKEND_DIR / ".env"

# 一级维度（权重之和 = 1；若后续引擎聚合有显式权重，以此处为准可改）
L1_DEFS = [
    {"code": "L1_DATA", "name": "数据合规性", "weight": Decimal("0.35"), "sort": 1},
    {"code": "L1_ALGO", "name": "算法合规性", "weight": Decimal("0.35"), "sort": 2},
    {"code": "L1_CONTENT", "name": "内容合规性", "weight": Decimal("0.30"), "sort": 3},
]
L1_CODE_BY_NAME = {d["name"]: d["code"] for d in L1_DEFS}

NEW_COLUMNS = [
    ("task_id", "`task_id` BIGINT NULL COMMENT '关联监管任务 ID'"),
    ("subgraph_ref", "`subgraph_ref` VARCHAR(255) NULL COMMENT '证据子图快照 Redis key'"),
    ("subgraph_hash", "`subgraph_hash` VARCHAR(64) NULL COMMENT '证据子图指纹'"),
    ("evidence_package", "`evidence_package` JSON NULL COMMENT '证据包摘要'"),
    ("community_result", "`community_result` JSON NULL COMMENT '群体发现结果'"),
    ("transmission_result", "`transmission_result` JSON NULL COMMENT '风险传导结果'"),
]

# compliance_evaluation 增列（冻结 v1：每次评价记录指标定义版本 + 规则版本）
EVAL_NEW_COLUMNS = [
    ("indicator_definition_version", "`indicator_definition_version` INT NULL COMMENT '指标定义版本'"),
    ("rule_version", "`rule_version` INT NULL COMMENT '规则版本（Phase 2B 填充）'"),
]


def load_cfg() -> dict[str, str]:
    cfg: dict[str, str] = {}
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        cfg[k.strip()] = v.strip()
    return cfg


async def column_exists(conn, table: str, column: str) -> bool:
    r = await conn.execute(
        text(
            "SELECT 1 FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :t AND COLUMN_NAME = :c"
        ),
        {"t": table, "c": column},
    )
    return r.first() is not None


async def index_exists(conn, table: str, index: str) -> bool:
    r = await conn.execute(
        text(
            "SELECT 1 FROM information_schema.STATISTICS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :t AND INDEX_NAME = :i LIMIT 1"
        ),
        {"t": table, "i": index},
    )
    return r.first() is not None


def _build_seed() -> tuple[list[dict], list[dict]]:
    """由 34 指标定义推导维度层级 + 指标种子（含权重）。"""
    # 二级编码：按首次出现顺序，L1 前缀 + 序号（确定、稳定）
    l2_seq: dict[tuple[str, str], int] = {}
    l2_order: list[tuple[str, str, str]] = []  # (l1_code, l2_name, code)
    for ind in INDICATOR_DEFINITIONS:
        l1_code = L1_CODE_BY_NAME[ind["l1"]]
        key = (l1_code, ind["l2"])
        if key not in l2_seq:
            l2_seq[key] = len(l2_seq) + 1
            l2_order.append((l1_code, ind["l2"], f"{l1_code}_L2_{l2_seq[key]:02d}"))
    l2_code_by = {(c, n): code for c, n, code in l2_order}

    # 各一级下三级指标数量 → 等权（同 l1 内归一，权重之和精确 = 1.0）
    counts: dict[str, int] = {}
    for ind in INDICATOR_DEFINITIONS:
        counts[ind["l1"]] = counts.get(ind["l1"], 0) + 1

    # base = floor(1/n, 6 位小数)；该一级最后一项吸收余数，避免 1/n 量化漂移
    # （例如 n=12：11×0.083333 + 0.083337 = 1.000000）。
    l1_base: dict[str, Decimal] = {}
    l1_remainder: dict[str, Decimal] = {}
    for l1_name, n in counts.items():
        base = (Decimal(1) / Decimal(n)).quantize(Decimal("0.000001"), rounding=ROUND_DOWN)
        l1_base[l1_name] = base
        l1_remainder[l1_name] = Decimal("1.000000") - base * Decimal(n - 1)

    dim_rows: list[dict] = []
    for d in L1_DEFS:
        dim_rows.append({
            "level": "l1", "code": d["code"], "name": d["name"],
            "parent_code": None, "weight": d["weight"], "sort_order": d["sort"],
        })
    for i, (l1_code, l2_name, code) in enumerate(l2_order, start=1):
        dim_rows.append({
            "level": "l2", "code": code, "name": l2_name,
            "parent_code": l1_code, "weight": None, "sort_order": i,
        })

    def_rows: list[dict] = []
    l1_pos: dict[str, int] = {}
    for i, ind in enumerate(INDICATOR_DEFINITIONS):
        l1_code = L1_CODE_BY_NAME[ind["l1"]]
        l2_code = l2_code_by[(l1_code, ind["l2"])]
        l1_name = ind["l1"]
        l1_pos[l1_name] = l1_pos.get(l1_name, 0) + 1
        weight = (
            l1_remainder[l1_name]
            if l1_pos[l1_name] == counts[l1_name]
            else l1_base[l1_name]
        )
        def_rows.append({
            "code": ind["id"],
            "l1_code": l1_code,
            "l2_code": l2_code,
            "l3_name": ind["l3"],
            "category": ind["category"],
            "weight": weight,
            "base_score": ind["default"],
            "deduction_rules": None,
            "bonus_rules": None,
            "risk_threshold": None,
            "evidence_requirement": None,
            "law_mapping": None,
            "version": 1,
            "status": "active",
            "sort_order": i + 1,
        })
    return dim_rows, def_rows


async def main() -> None:
    cfg = load_cfg()
    url = (
        f"mysql+asyncmy://{cfg['MYSQL_USER']}:{cfg['MYSQL_PASSWORD']}"
        f"@{cfg['MYSQL_HOST']}:{cfg['MYSQL_PORT']}/{cfg['MYSQL_DATABASE']}?charset=utf8mb4"
    )
    engine = create_async_engine(url, echo=False)

    async with engine.begin() as conn:
        print("== 1. 建表（create_all，checkfirst 幂等）==")
        await conn.run_sync(Base.metadata.create_all)
        print("  OK：7 张合规领域表 + 其余表已确保存在")

        print("== 2. governance_analysis 增列 ==")
        for col, ddl in NEW_COLUMNS:
            if await column_exists(conn, "governance_analysis", col):
                print(f"  - 已存在 {col}")
            else:
                await conn.execute(text(f"ALTER TABLE governance_analysis ADD COLUMN {ddl}"))
                print(f"  + 新增列 {col}")

        print("== 2b. compliance_evaluation 增列（版本追溯）==")
        for col, ddl in EVAL_NEW_COLUMNS:
            if await column_exists(conn, "compliance_evaluation", col):
                print(f"  - 已存在 {col}")
            else:
                await conn.execute(text(f"ALTER TABLE compliance_evaluation ADD COLUMN {ddl}"))
                print(f"  + 新增列 {col}")

        print("== 3. 索引 ==")
        if await index_exists(conn, "governance_analysis", "idx_ga_task_id"):
            print("  - idx_ga_task_id 已存在")
        else:
            await conn.execute(text(
                "CREATE INDEX idx_ga_task_id ON governance_analysis (task_id)"
            ))
            print("  + 已创建 idx_ga_task_id")

        print("== 4. 种子指标维度 + 34 指标定义 ==")
        force = "--force" in sys.argv
        if force:
            await conn.execute(text("DELETE FROM indicator_definition"))
            await conn.execute(text("DELETE FROM indicator_dimension"))
            print("  ! --force：已清空 indicator_definition / indicator_dimension")
        r = await conn.execute(text("SELECT COUNT(*) FROM indicator_definition"))
        if r.scalar() and not force:
            print("  - indicator_definition 已有数据，跳过种子")
        else:
            dim_rows, def_rows = _build_seed()
            await conn.execute(insert(IndicatorDimension.__table__), dim_rows)
            await conn.execute(insert(IndicatorDefinition.__table__), def_rows)
            print(f"  + indicator_dimension 写入 {len(dim_rows)} 行（3 个 l1 + {len(dim_rows)-3} 个 l2）")
            print(f"  + indicator_definition 写入 {len(def_rows)} 行（34 个三级指标，version=1）")

        # 结果汇总
        print("== 结果汇总 ==")
        async def cnt(sql):
            return (await conn.execute(text(sql))).scalar()

        dim_total = await cnt("SELECT COUNT(*) FROM indicator_dimension")
        def_total = await cnt("SELECT COUNT(*) FROM indicator_definition")
        def_active = await cnt(
            "SELECT COUNT(*) FROM indicator_definition WHERE status='active'"
        )
        print(f"  indicator_dimension: {dim_total}")
        print(f"  indicator_definition: {def_total}")
        print(f"  indicator_definition.active: {def_active}")

    await engine.dispose()
    print("DONE")


if __name__ == "__main__":
    asyncio.run(main())
